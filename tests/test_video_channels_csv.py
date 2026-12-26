import io
from app.video_channels import VideoChannelsCSVAdapter
from app.models.standard import StandardMetricStore

def test_csv_variants_and_missing_values(tmp_path):
    a=VideoChannelsCSVAdapter(); rows=a.parse(io.BytesIO(('视频描述,发布时间,播放量,点赞数,评论数\n春游,2024/01/02,1,2,\n').encode()))
    assert len(rows)==1 and rows[0].view_count==1 and rows[0].like_count==2 and rows[0].share_count is None

def test_duplicate_upsert(tmp_path):
    a=VideoChannelsCSVAdapter(); rows=a.parse(io.BytesIO(('标题,发布时间,播放量\nA,2024-01-01,1\n').encode())); s=StandardMetricStore(str(tmp_path/'x.db')); assert s.save(rows)==1; assert s.save(rows)==1; assert len(s.list('video_channels'))==1

def test_unknown_columns_warn():
    a=VideoChannelsCSVAdapter(); rows=a.parse(io.BytesIO(b'foo,bar\nx,y\n')); assert rows and a.warnings
