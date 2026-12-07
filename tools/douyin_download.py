"""
抖音视频下载器

用法:
  python tools/douyin_download.py <短链接> [输出文件名]

原理: 解析短链接获取重定向后的视频ID，用移动端API获取无水印视频地址。
"""
import re
import sys
import requests

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36",
    "Referer": "https://www.douyin.com/",
}


def resolve_short_url(short_url):
    """解析短链接 → 获取视频ID"""
    resp = requests.get(short_url, headers=HEADERS, allow_redirects=False, timeout=10)
    location = resp.headers.get("Location", "")
    if not location:
        # 有时候短链接直接302到最终页面
        resp = requests.get(short_url, headers=HEADERS, timeout=10)
        location = resp.url
    m = re.search(r"/video/(\d+)", location)
    if m:
        return m.group(1)
    print(f"无法从 URL 提取视频ID: {location}")
    return None


def get_video_url(video_id):
    """通过移动端API获取视频下载地址"""
    api_url = f"https://www.iesdouyin.com/share/video/{video_id}/"
    resp = requests.get(api_url, headers=HEADERS, timeout=10)

    # 尝试从页面提取视频URL
    # 方法1: 从 SSR 数据中提取
    patterns = [
        r'"playAddr":\s*\[?\{\s*"src":\s*"([^"]+)"',
        r'"play_addr".*?"url_list":\s*\["([^"]+)"',
        r'playAddr.*?src["\s:]+([^"]+\.mp4[^"]*)',
    ]
    for pat in patterns:
        m = re.search(pat, resp.text)
        if m:
            url = m.group(1).replace("\\u002F", "/").replace("\\", "")
            return url

    # 方法2: 使用另一个API
    api2 = f"https://www.douyin.com/aweme/v1/web/aweme/detail/?aweme_id={video_id}"
    headers2 = {
        **HEADERS,
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    }
    try:
        resp2 = requests.get(api2, headers=headers2, timeout=10)
        data = resp2.json()
        urls = data.get("aweme_detail", {}).get("video", {}).get("play_addr", {}).get("url_list", [])
        if urls:
            return urls[0]
    except Exception:
        pass

    return None


def download_video(url, output_path):
    """下载视频文件"""
    print(f"下载中: {output_path}")
    resp = requests.get(url, headers=HEADERS, stream=True, timeout=60)
    resp.raise_for_status()

    total = int(resp.headers.get("content-length", 0))
    downloaded = 0

    with open(output_path, "wb") as f:
        for chunk in resp.iter_content(chunk_size=1024 * 1024):
            f.write(chunk)
            downloaded += len(chunk)
            if total > 0:
                pct = downloaded / total * 100
                mb = downloaded / 1024 / 1024
                print(f"\r  {mb:.1f} MB ({pct:.0f}%)", end="", flush=True)
            else:
                mb = downloaded / 1024 / 1024
                print(f"\r  {mb:.1f} MB", end="", flush=True)

    print(f"\n完成: {output_path} ({downloaded / 1024 / 1024:.1f} MB)")


def main():
    if len(sys.argv) < 2:
        print("用法: python tools/douyin_download.py <抖音链接> [输出文件名]")
        sys.exit(1)

    url = sys.argv[1]
    output = sys.argv[2] if len(sys.argv) > 2 else None

    print(f"解析链接: {url}")
    video_id = resolve_short_url(url)
    if not video_id:
        print("解析失败")
        sys.exit(1)

    print(f"视频ID: {video_id}")

    video_url = get_video_url(video_id)
    if not video_url:
        print("无法获取视频下载地址")
        print(f"请手动在浏览器打开: https://www.douyin.com/video/{video_id}")
        print("然后用浏览器开发者工具(F12) → Network → 找到 .mp4 请求 → 右键复制URL")
        sys.exit(1)

    if not output:
        output = f"douyin_{video_id}.mp4"

    download_video(video_url, output)


if __name__ == "__main__":
    main()
