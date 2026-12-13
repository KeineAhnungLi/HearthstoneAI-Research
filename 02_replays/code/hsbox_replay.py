"""Read-only HSBox replay research adapter; NOT a gameplay/event decoder.

Download route observed in the official client-home JavaScript, 2026-11-18.
Container layout inferred from one supplied HSAR v1 sample. Unknown fields
remain unknown; high-entropy payload is preserved and never treated as events.
No client hooks, account credentials or game process access are used.
"""
import argparse
import hashlib
import json
import re
import struct
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

MAX_BYTES = 64 * 1024 * 1024
ID_PATTERN = re.compile(r'[0-9a-fA-F]{32}')
SOURCE = 'https://hs-web.lushi.163.com/client-home/js/main.js'


def replay_url(replay_id):
    if not isinstance(replay_id, str) or not ID_PATTERN.fullmatch(replay_id):
        raise ValueError('录像 ID 必须为 32 位十六进制字符。')
    return 'https://ok.166.net/lushi-replay/hsang%2F' + replay_id.lower()


def download(replay_id):
    url = replay_url(replay_id)
    request = urllib.request.Request(url, headers={'User-Agent': 'SoloStone-local-replay-research/1'})
    with urllib.request.urlopen(request, timeout=30) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('录像超过 64 MiB，停止解析。')
    # Validate before saving an HTTP error page or a mismatched replay.
    inspect(data, expected_id=replay_id)
    return data


def metadata_triplet(data):
    """Only the observed MessagePack [string, uint32, uint32] schema.

    This deliberately rejects other schemas instead of guessing field values.
    """
    if len(data) < 12 or data[0] != 0x93:
        raise ValueError('尚不支持此元数据结构。')
    marker, pos = data[1], 2
    if 0xA0 <= marker <= 0xBF:
        size = marker & 31
    elif marker == 0xD9 and len(data) >= 3:
        size, pos = data[2], 3
    elif marker == 0xDA and len(data) >= 4:
        size, pos = struct.unpack_from('>H', data, 2)[0], 4
    else:
        raise ValueError('尚不支持此名称编码。')
    end = pos + size
    if end + 10 != len(data) or data[end] != 0xCE or data[end + 5] != 0xCE:
        raise ValueError('元数据字段长度或时间戳编码不符。')
    return data[pos:end].decode('utf-8'), struct.unpack_from('>I', data, end + 1)[0], struct.unpack_from('>I', data, end + 6)[0]


def inspect(data, expected_id=None):
    if len(data) > MAX_BYTES or len(data) < 12 or data[:4] != b'HSAR':
        raise ValueError('不是可识别的 HSAR 文件，或长度超限。')
    version, header_size = struct.unpack_from('>II', data, 4)
    if version != 1:
        raise ValueError('目前仅分析了网络 HSAR v1 封装；本地 Protobuf 格式需独立适配。')
    if header_size < 56 or header_size > 1024 * 1024 or len(data) < 12 + header_size:
        raise ValueError('HSAR 头部长度异常。')
    replay_id = data[12:44].decode('ascii')
    replay_url(replay_id)
    if expected_id is not None and replay_id.lower() != expected_id.lower():
        raise ValueError('文件内录像 ID 与请求不一致。')
    metadata_size, payload_size = struct.unpack_from('>II', data, 60)
    if header_size != 56 + metadata_size or len(data) != 12 + header_size + payload_size:
        raise ValueError('HSAR 元数据/主体长度不一致；文件可能损坏或格式已变化。')
    result = {
        'provider': 'netease-hsbox', 'replayId': replay_id,
        'status': 'metadata-only', 'playable': False, 'eventsDecoded': False,
        'containerVersion': version, 'fileBytes': len(data),
        'sha256': hashlib.sha256(data).hexdigest(),
        'headerBytesAfterPrefix': header_size, 'metadataBytes': metadata_size,
        'payloadOffset': 12 + header_size, 'payloadBytes': payload_size,
        'opaqueHeader16Hex': data[44:60].hex(),
        'sourceUrl': replay_url(replay_id), 'routeEvidence': SOURCE,
        'limitations': [
            '仅确认外层结构；16 字节字段的意义未知，不能当作已验证校验和或解密密钥。',
            '主体未解码；疑似加密/压缩封装，算法尚未确认。',
            '未获得卡组、出牌、目标、攻击和回合事件；不能在本地棋盘播放或续玩。',
            '格式推断来自一个网络样本，不能声称所有盒子版本均兼容。',
        ],
    }
    try:
        name, start, end = metadata_triplet(data[68:68 + metadata_size])
        tz = timezone(timedelta(hours=8))
        result['metadata'] = {
            'rawFields': [name, start, end],
            'name': name,
            'startTimeAssumingUnixSeconds': datetime.fromtimestamp(start, tz).isoformat(),
            'endTimeAssumingUnixSeconds': datetime.fromtimestamp(end, tz).isoformat(),
            'durationSecondsAssumingStartEnd': end - start,
            'semanticStatus': '字段形状已解析；名称归属和起止时间含义待客户端核对。',
        }
    except (ValueError, OverflowError, OSError) as exc:
        result['metadataError'] = str(exc)
        result['status'] = 'container-only'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--code', help='从官方 CDN 下载这一个录像 ID')
    inputs.add_argument('--file', type=Path, help='只读取本地 HSAR 文件')
    parser.add_argument('--output', type=Path, default=Path(__file__).parent / 'local' / 'replays')
    args = parser.parse_args()
    try:
        if args.code:
            data = download(args.code)
        else:
            if args.file.stat().st_size > MAX_BYTES:
                raise ValueError('录像超过 64 MiB。')
            data = args.file.read_bytes()
        report = inspect(data, expected_id=args.code)
        args.output.mkdir(parents=True, exist_ok=True)
        dest = args.output / (report['replayId'] + '.hsar')
        if dest.exists() and dest.read_bytes() != data:
            raise ValueError('同 ID 已有不同文件，保留原文件并停止覆盖。')
        dest.write_bytes(data)
        report['localFile'] = str(dest.resolve())
        text = json.dumps(report, ensure_ascii=False, indent=2)
        dest.with_suffix('.json').write_text(text + '\n', encoding='utf-8')
        print(text)
    except (ValueError, OSError, UnicodeError) as exc:
        parser.exit(1, f'读取失败：{exc}\n')


if __name__ == '__main__':
    main()
