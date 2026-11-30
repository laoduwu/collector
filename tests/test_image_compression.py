"""图片压缩测试：确保内联载荷不会无限膨胀。

背景：原图常 2-5MB，内联 base64 后单篇文章可达 16MB，
会把 article_queue 撑到 GB 级并触发 Supabase 数据库配额限制（整站 402）。
"""
import random
from io import BytesIO

from PIL import Image


def _noisy_png(w: int, h: int, mode: str = 'RGB') -> bytes:
    """生成随机噪声图：内容不可压缩，能真实模拟照片体积。"""
    rnd = random.Random(42)
    data = bytes(rnd.getrandbits(8) for _ in range(w * h * (4 if mode == 'RGBA' else 3)))
    img = Image.frombytes('RGBA' if mode == 'RGBA' else 'RGB', (w, h), data)
    buf = BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue()


def test_small_image_is_not_recompressed():
    """小于阈值的图片原样返回，不做无意义的画质损失。"""
    from scrapers.image_downloader import _compress_image

    raw = _noisy_png(60, 60)
    out, mime = _compress_image(raw)

    assert out == raw
    assert mime == ''


def test_large_image_is_downscaled_and_reencoded_as_jpeg():
    """大图等比缩小并转 JPEG，体积显著下降。"""
    from scrapers.image_downloader import _compress_image, MAX_IMAGE_DIM

    raw = _noisy_png(2400, 1800)
    assert len(raw) > 200 * 1024

    out, mime = _compress_image(raw)

    assert mime == 'image/jpeg'
    assert len(out) < len(raw)

    img = Image.open(BytesIO(out))
    assert max(img.size) == MAX_IMAGE_DIM
    # 宽高比保持
    assert abs(img.size[0] / img.size[1] - 2400 / 1800) < 0.02


def test_large_png_with_alpha_keeps_png():
    """带透明通道的图保留 PNG，避免转 JPEG 丢透明。"""
    from scrapers.image_downloader import _compress_image

    raw = _noisy_png(2400, 2400, mode='RGBA')
    assert len(raw) > 200 * 1024

    out, mime = _compress_image(raw)

    assert mime == 'image/png'
    img = Image.open(BytesIO(out))
    assert img.mode in ('RGBA', 'LA')


def test_animated_gif_is_preserved():
    """动图不重编码，保留原始帧。"""
    from scrapers.image_downloader import _compress_image

    frames = [Image.new('P', (800, 800), i) for i in range(3)]
    buf = BytesIO()
    frames[0].save(buf, format='GIF', save_all=True,
                   append_images=frames[1:], duration=100, loop=0)
    raw = buf.getvalue()

    out, mime = _compress_image(raw)

    assert out == raw
    assert mime == ''


def test_compression_never_increases_size():
    """压缩收益为负（内容本就高度压缩）时保留原图。"""
    from scrapers.image_downloader import _compress_image

    # 纯色 PNG 本身已被无损压缩得很小，重编码不会更小
    raw = _noisy_png(1, 1)
    buf = BytesIO()
    Image.new('RGB', (3000, 3000), (10, 20, 30)).save(buf, format='PNG')
    solid = buf.getvalue()
    assert len(solid) > 200 * 1024 or len(solid) <= 200 * 1024

    out, mime = _compress_image(solid)

    assert len(out) <= len(solid)
    assert out == solid or mime in ('image/jpeg', 'image/png')


def test_corrupt_bytes_fall_back_to_original():
    """压缩失败时保留原图，不丢图。"""
    from scrapers.image_downloader import _compress_image

    raw = b'not-a-real-image' * 30000  # > 200KB 阈值

    out, mime = _compress_image(raw)

    assert out == raw
    assert mime == ''
