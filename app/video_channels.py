from __future__ import annotations
import csv, io, re
from datetime import datetime, timezone
from app.platforms import StandardVideoMetric
from app.csv_validation import decode_csv, match_columns, parse_count, parse_date

class VideoChannelsCSVAdapter:
    platform_name = "video_channels"
    source_type = "import"
    aliases = {"view_count": ["\u64ad\u653e\u91cf"], "like_count": ["\u70b9\u8d5e\u6570"], "comment_count": ["\u8bc4\u8bba\u6570"], "share_count": ["\u5206\u4eab\u6570"], "published_at": ["\u53d1\u5e03\u65f6\u95f4"], "title": ["\u89c6\u9891\u63cf\u8ff0", "\u6807\u9898"]}
    def parse(self, csv_file):
        data = csv_file.read() if hasattr(csv_file, "read") else csv_file
        text = decode_csv(data)
        reader = csv.DictReader(io.StringIO(text)); headers = reader.fieldnames or []; self.warnings=[]; mapping={}
        for key, names in self.aliases.items():
            found = next((h for h in headers if h in names), None) or next((h for h in headers if any(n in h for n in names)), None)
            if found: mapping[key]=found
            else: self.warnings.append(f"\u672a\u627e\u5230\u5217\uff1a{names[0]}")
        mapping = match_columns(headers, self.aliases)
        out=[]
        for i,row in enumerate(reader,1):
            title=(row.get(mapping.get("title",""),"") or "").strip(); raw_date=(row.get(mapping.get("published_at",""),"") or "").strip(); dt=None
            for fmt in ("%Y-%m-%d %H:%M:%S","%Y/%m/%d %H:%M:%S","%Y-%m-%d","%Y/%m/%d"):
                try: dt=datetime.strptime(raw_date,fmt); break
                except ValueError: pass
            try: dt = parse_date(raw_date)
            except ValueError: pass
            key=f"{title or '\u89c6\u9891\u53f7_\u672a\u77e5\u6807\u9898_'+str(i)}_{raw_date}"
            def num(k):
                val=row.get(mapping.get(k,""),"") or ""
                try: return parse_count(val)
                except ValueError: return None
            out.append(StandardVideoMetric("video_channels","video_channels",key,title or None,dt,num("view_count"),num("like_count"),num("comment_count"),num("share_count"),datetime.now(timezone.utc),"import"))
        return out
    def normalize_to_standard(self, raw): return raw
