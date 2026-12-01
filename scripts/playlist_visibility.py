"""Keep failed channels in the refresh inventory and publish only checked streams."""
import argparse
from collections import Counter
import json

from refresh import ROOT, attributes, health_key, identity, parse


def load_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def split_playlist(text):
    """Keep the header and channel blocks verbatim, including player options."""
    lines = text.splitlines(keepends=True)
    starts = [index for index, line in enumerate(lines) if line.startswith('#EXTINF:')]
    if not lines or lines[0].strip() != '#EXTM3U':
        raise ValueError('Invalid IPTV playlist header')
    header = ''.join(lines[:starts[0]]) if starts else text
    blocks = [''.join(lines[start:end]) for start, end in zip(starts, starts[1:] + [len(lines)])]
    return header, blocks


def read_entry(block):
    entries = parse(block)
    if len(entries) != 1:
        raise ValueError('Invalid channel block in IPTV inventory')
    return entries[0]


def restore(root):
    playlist = root / 'playlist.m3u8'
    text = playlist.read_text(encoding='utf-8')
    _, visible = split_playlist(text)
    health_path = root / 'health.json'
    if not health_path.exists():
        return
    known = {health_key(read_entry(block)) for block in visible}
    restored = []
    for block in load_json(health_path).get('hidden_playlist_blocks', []):
        key = health_key(read_entry(block))
        if key not in known:
            restored.append(block)
            known.add(key)
    if restored:
        playlist.write_text(text.rstrip('\n') + '\n' + ''.join(restored), encoding='utf-8')


def publish(root):
    playlist = root / 'playlist.m3u8'
    header, blocks = split_playlist(playlist.read_text(encoding='utf-8'))
    health_path = root / 'health.json'
    health = load_json(health_path)
    channels = health['channels']
    visible, hidden, entries = [], [], []
    for block in blocks:
        entry = read_entry(block)
        check = channels.get(health_key(entry), {})
        if check.get('url') == entry['url'] and check.get('check', {}).get('ok') is True:
            visible.append(block)
            entries.append(entry)
        else:
            hidden.append(block)

    overview_path = root / 'LAST_RUN.json'
    overview = load_json(overview_path)
    published_ids = {identity(entry) for entry in entries}
    overview.update(
        channels=len(visible),
        healthy=len(visible),
        tracked_channels=len(blocks),
        hidden_channels=len(hidden),
        groups=dict(Counter(attributes(entry).get('group-title', '') for entry in entries)),
        required_channels={cid: cid.casefold() in published_ids for cid in overview.get('required_channels', {})},
    )
    health['hidden_playlist_blocks'] = hidden
    write_json(health_path, health)
    write_json(overview_path, overview)
    playlist.write_text(header + ''.join(visible), encoding='utf-8')
    print(f'Published: {len(visible)}. Hidden and tracked for recheck: {len(hidden)}.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=('restore', 'publish'))
    args = parser.parse_args()
    (restore if args.phase == 'restore' else publish)(ROOT)
