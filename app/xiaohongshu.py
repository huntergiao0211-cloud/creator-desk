"""Local CSV import only; no Xiaohongshu network access."""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from app.platforms import StandardVideoMetric


DEFAULT_COLUMN_MAPPING = {
    'title': ['标题', '笔记标题', '笔记名称'],
    'published_at': ['发布时间', '发布日期', '发布日'],
    'view_count': ['阅读量', '观看量', '浏览量'],
    'like_count': ['点赞', '点赞数'],
    'comment_count': ['评论', '评论数'],
    'share_count': ['分享', '分享数', '转发'],
    'interaction_total': ['互动量', '互动量合计', '总互动量'],
}


class XiaohongshuCSVAdapter:
    platform_name = 'xiaohongshu'
    source_type = 'import'

    def __init__(self, column_mapping=None, account_name='xiaohongshu'):
        self.column_mapping = {k: list(v) for k, v in DEFAULT_COLUMN_MAPPING.items()}
        if column_mapping:
            for key, names in column_mapping.items():
                if key not in self.column_mapping or not isinstance(names, list) or not names or not all(isinstance(n, str) and n.strip() for n in names):
                    raise ValueError('列名映射必须是标准字段到非空列名数组的对象')
                self.column_mapping[key] = names
        self.account_name = account_name
        self.warnings = []
        self.skipped = 0

    def fetch_or_parse(self, raw=None, **kwargs):
        return self.parse(raw)

    def normalize_to_standard(self, raw):
        return raw if isinstance(raw, list) else self.parse(raw)

    def _warn(self, message):
        if message not in self.warnings:
            self.warnings.append(message)

    def _count(self, raw, line, name):
        value = (raw or '').strip().replace(',', '').replace('，', '')
        if value in ('', '-', '—', '--', '暂无', 'N/A'):
            return None
        try:
            match = re.fullmatch(r'(\d+(?:\.\d+)?)\s*(万|亿)?', value)
            if not match:
                raise ValueError()
            result = Decimal(match[1]) * {'万': 10000, '亿': 100000000, None: 1}[match[2]]
            if result != result.to_integral_value() or result > 9223372036854775807:
                raise ValueError()
            return int(result)
        except (ValueError, InvalidOperation):
            self._warn(f'第 {line} 行 {name} 无法解析，已置为空')
            return None

    def parse(self, csv_file):
        self.warnings, self.skipped = [], 0
        data = csv_file.read() if hasattr(csv_file, 'read') else csv_file
        if isinstance(data, bytes):
            for encoding in ('utf-8-sig', 'gb18030'):
                try:
                    text = data.decode(encoding)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                raise ValueError('无法识别 CSV 编码，请导出 UTF-8 CSV')
        else:
            text = str(data).lstrip('\ufeff')
        try:
            dialect = csv.Sniffer().sniff(text[:8192], delimiters=',;\t')
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(io.StringIO(text), dialect=dialect, strict=True)
        headers = reader.fieldnames or []
        mapping = {}
        for field, aliases in self.column_mapping.items():
            # Priority belongs to the configured alias, never CSV column order.
            for alias in aliases:
                found = next((h for h in headers if h.strip() == alias), None)
                if found is None:
                    found = next((h for h in headers if alias in h and '率' not in h), None)
                if found is not None:
                    mapping[field] = found
                    break
            if field not in mapping and field != 'interaction_total':
                self._warn(f'未找到 {field} 列（{aliases[0]}），将留空')
        result = []
        fetched_at = datetime.now(timezone.utc)
        for row in reader:
            line = reader.line_num
            if None in row:
                self.skipped += 1
                self._warn(f'第 {line} 行列数超出表头，已跳过')
                continue
            get = lambda field: (row.get(mapping.get(field)) or '').strip()
            if not mapping or not any(get(k) for k in mapping):
                self.skipped += 1
                continue
            title, raw_date = get('title'), get('published_at')
            if not title:
                self.skipped += 1
                self._warn(f'第 {line} 行缺少标题，无法生成稳定键，已跳过')
                continue
            published_at = None
            if raw_date:
                try:
                    published_at = datetime.fromisoformat(raw_date.replace('/', '-').replace('年', '-').replace('月', '-').replace('日', ''))
                except ValueError:
                    self._warn(f'第 {line} 行发布时间无法解析，已置为空')
            notes = []
            if 'view_count' in mapping:
                notes.append(f"view_count 原始列名：{mapping['view_count']}；小红书为阅读量，与 TikTok 播放量语义不同")
            details = ('like_count', 'comment_count', 'share_count')
            aggregate_only = bool(get('interaction_total')) and not any(get(k) for k in details)
            if aggregate_only:
                notes.append('互动量为合计值，未拆分')
                self._warn(f'第 {line} 行：互动量为合计值，未拆分')
            counts = {k: None if aggregate_only else self._count(get(k), line, k) for k in details}
            # TODO: replace title/date identity with an official note ID if exports add it.
            key = json.dumps([title, published_at.isoformat() if published_at else raw_date], ensure_ascii=False)
            result.append(StandardVideoMetric(
                platform=self.platform_name, account_name=self.account_name,
                video_id_or_title=key, title=title, published_at=published_at,
                view_count=self._count(get('view_count'), line, 'view_count'),
                **counts, fetched_at=fetched_at, source_type=self.source_type,
                source_note='；'.join(notes) or None,
            ))
        return result
