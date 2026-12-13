"""Burn Mage identity, ranked standard and holdout gates."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlparse
import xml.etree.ElementTree as ET

OUT = Path(__file__).resolve().parent
LOCAL = OUT.parents[1]
CORPUS = LOCAL / 'replay-repair-1203/corpus'
META = LOCAL / 'dh-pilot-1212/diagnostics/meta-1213'
CATALOG = LOCAL / 'repair-1212/v3722r302/hearthstone/solostone/data/engine-catalog.json'
LEGACY = Path('local')
CT, SEAL = 'TIME_855', 'BE_EVENT_101'
TZ = timezone(timedelta(hours=8))


def read(p):
    return json.loads(p.read_bytes().decode('utf-8-sig'))


def write(p, data):
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def local(p):
    p = Path(p)
    if p.is_relative_to(LEGACY):
        copy = LOCAL / p.relative_to(LEGACY)
        if copy.exists():
            return copy
    return p


def family(name):
    return re.sub('[^a-z]', '', (name or '').lower()) in ('burnmage','facemage')


def identity(row):
    url = urlparse(row.get('url') or '')
    if url.hostname == 'replays.firestoneapp.com':
        key = parse_qs(url.query).get('reviewId', [''])[0]
        if re.fullmatch(r'[a-fA-F0-9-]{36}', key):
            return 'firestone:' + key.lower()
    if url.hostname == 'hsreplay.net':
        m = re.fullmatch(r'/(?:uploads/upload|replay)/([a-zA-Z0-9]{10,40})/?', url.path)
        if m:
            return 'hsreplay:' + m[1]
    if row.get('provider') in ('hsreplay', 'firestone') and row.get('external_id'):
        return row['provider'] + ':' + row['external_id']


def rows(path):
    data = read(path)
    items = data.get('replays', [data]) if isinstance(data, dict) else data
    for r in items:
        if not isinstance(r, dict):
            continue
        if 'rows' in r:
            for x in r['rows']:
                yield dict(x, discovery_source=r.get('url'), discovered_at=r.get('captured_at'))
        else:
            yield r


def position(value, numeric=False):
    """Only an explicitly labelled Legend place. Never read rank bracket/filter as placement."""
    text = str(value).strip()
    if numeric and re.fullmatch(r'[1-9]\d*', text):
        return int(text)
    number = r'#?\s*([1-9]\d{0,2}(?:,\d{3})+|[1-9]\d*)'
    for rule in (number+r'\s*(?:legend|传说)', r'(?:legend|传说)\s*'+number):
        m = re.fullmatch(rule, text, re.I)
        if m:
            return int(m[1].replace(',', ''))


def rank_evidence(entries, player):
    explicit, labels = [], set()
    for key, val in player.items():
        if key in ('legendRank','legend_rank','legendPosition','rank'):
            n = position(val, key!='rank')
            if n:
                explicit.append(('xml_recorder.'+key, n))
    for row in entries:
        if row.get('rank'):
            labels.add(str(row['rank']).strip())
        for layer, source in [('manifest', row), ('metadata', row.get('metadata')),
                              ('provider_context', row.get('provider_context')),
                              ('download.metadata', (row.get('download') or {}).get('metadata'))]:
            if not source:
                continue
            for key in ('playerLegendRank','player_legend_rank','playerLegendPosition',
                        'recorderLegendRank','playerRank','player_rank'):
                val = source.get(key)
                n = position(val, 'legend' in key.lower())
                if isinstance(val, dict):
                    n = position(val.get('legendRank') or val.get('legend_rank'), True)
                if n:
                    explicit.append((layer+'.'+key, n))
    places = {n for _, n in explicit}
    listed = {position(x) for x in labels}
    number = next(iter(places)) if len(places)==1 else None
    directory = next(iter(listed)) if len(listed)==1 else None
    if len(places)>1 or len(listed)>1 or (places and labels and places!=listed):
        status='rank_conflict'
    elif number:
        status = 'recorder_top1000' if number<=1000 else 'recorder_outside_top1000'
    elif directory:
        status = 'listing_top1000_only' if directory<=1000 else 'listing_outside_top1000'
    elif labels:
        status='rank_not_numeric_legend'
    else:
        status='rank_missing'
    return dict(rank_status=status, player_legend_rank=number, listing_legend_rank=directory,
                listing_labels=sorted(labels), recorder_evidence=[list(v) for v in sorted(set(explicit))])


@lru_cache(None)
def references():
    decks = {k:Counter(v['cards']) for k,v in read(OUT.parent/'source/lists.json').items()}
    if len(decks)!=4 or any(sum(d.values())!=30 or not d[CT] or not d[SEAL] for d in decks.values()):
        raise ValueError('Unexpected benchmark deck lists')
    return decks


@lru_cache(None)
def dbfs():
    return {x['dbfId']:x['id'] for x in read(CATALOG) if x.get('dbfId')}


def version(build):
    s=str(build)
    if s=='260263':return '37.2.2'
    if s=='258741':return '37.2'
    return 'pre_37.2' if s.isdigit() and 0<int(s)<258741 else 'unverified_build'


def deck_evidence(deck):
    d = Counter(deck)
    overlap = {k:sum((d & ref).values()) for k,ref in references().items()}
    good = all(isinstance(k,str) and k and type(n) is int and 0<n<=2 for k,n in d.items())
    return dict(deck_size=sum(d.values()), full_deck=good and sum(d.values())==30,
                barrage=d[CT], burn_engine=d[SEAL], overlap=overlap, overlap_max=max(overlap.values()),
                exact_templates=[k for k,n in overlap.items() if n==30 and d==references()[k]])


def xml_header(path, metadata):
    """Stop after the opening Player elements. Only these are needed for identity and deck."""
    root, game, players, seed = {}, {}, [], None
    with path.open('rb') as stream:
        for phase, node in ET.iterparse(stream, events=('start','end')):
            if phase=='start':
                if node.tag=='HSReplay':
                    root=node.attrib
                elif node.tag=='Game':
                    game=node.attrib
                elif node.tag in ('FullEntity','Block','TagChange','ShowEntity'):
                    break
            elif node.tag=='GameEntity':
                tag=node.find("./Tag[@tag='2042']")
                seed=tag.get('value') if tag is not None else None
            elif node.tag=='Player':
                players.append(node)
    if len(players)!=2:
        raise ValueError('missing_player_headers')
    build=root.get('build') or game.get('buildNumber')
    seed=seed or game.get('gameSeed')
    accounts=sorted(((p.get('accountHi'),p.get('accountLo')) for p in players),key=str)
    match=sha(json.dumps([build,seed,accounts]).encode()) if seed and all(
        k not in ('','0',None) for pair in accounts for k in pair) else None
    own=[p for p in players if p.get('isMainPlayer')=='true' or p.find('Deck') is not None]
    if len(own)!=1 or own[0].get('isMainPlayer')=='false':
        raise ValueError('recorder_ambiguous')
    player=own[0]
    deck=Counter(e.get('id') for e in player.findall('./Deck/Card'))
    deck_source = 'xml_recorder_deck' if deck else None
    cls=str(metadata.get('playerClass','')).lower()
    if metadata.get('playerDecklist'):
        from hearthstone.deckstrings import Deck
        parsed=Deck.from_deckstring(metadata['playerDecklist'])
        by_id=Counter({dbfs()[k]:n for k,n in parsed.cards})
        if deck and deck!=by_id:
            raise ValueError('recorder_decks_disagree')
        deck=by_id
        deck_source='firestone_playerDecklist'
        if not cls and parsed.heroes==[637]:
            cls='mage'
    if not cls and deck:
        # Mage-only identifiers from the four reference lists.
        if set(deck).intersection({'TIME_855','BE_251','CATA_458'}):
            cls='mage'
    return dict(match_key=match, client=build, player_id=int(player.get('playerID')),
                format=game.get('format') or game.get('formatType'), game_type=game.get('gameType') or game.get('type'),
                player_class=cls, deck=deck, deck_source=deck_source,
                played_at=metadata.get('creationDate') or game.get('ts')), player.attrib


def protected_fields():
    protected={k:set(v) for k,v in read(CORPUS/'protected-aliases.json').items()}
    for x in read(CORPUS/'ssr-inventory.json'):
        if x['status']=='protected':
            for k,vals in protected.items():
                if x.get(k):
                    vals.add(x[k])
    return protected


def blocked(row, denied):
    return any(row.get(k) in vals for k,vals in denied.items())


def assess(x, entries, denied):
    key=x['provider_id']
    p=x['xml_path']
    out={k:x.get(k) for k in ('provider_id','replay_id','source_sha256','match_key','client','played_at')}
    out.update(xml_path=str(p), source_label=x.get('listing'), reasons=[])
    reasons=out['reasons']
    old=x.get('original')
    deck=old['deck'] if old else {}
    attrs={}
    if p.name!='source.xml' or not p.is_file():
        reasons.append('raw_xml_missing')
    elif not x.get('source_sha256') or sha(p.read_bytes())!=x['source_sha256']:
        reasons.append('raw_sha256_mismatch')
    else:
        meta=x.get('metadata',{})
        side=p.with_name('download.json')
        if side.is_file():
            d=read(side)
            if identity(d)==key and d.get('sha256')==x['source_sha256']:
                meta=d.get('metadata') or meta
                entries=entries+[d]
        try:
            header,attrs=xml_header(p,meta)
            if blocked(header,denied):
                return None
            if header['game_type']!='7' or header['format']!='2':
                reasons.append('not_ranked_standard')
            if header['player_class']!='mage':
                reasons.append('mage_not_confirmed')
            if x.get('match_key') and header['match_key'] and x['match_key']!=header['match_key']:
                reasons.append('match_key_mismatch')
            if old and (deck!=header['deck'] or x['decision_player_id']!=header['player_id']
                        or x['client']!=header['client']):
                reasons.append('frozen_recorder_mismatch')
            deck=header['deck']
            out.update({k:v for k,v in header.items() if k!='deck' and v is not None})
        except (ET.ParseError, ValueError, KeyError, TypeError, IndexError, EOFError) as error:
            reasons.append('header_error_'+type(error).__name__)
    if not old and not CT in deck and not any(family(r.get('deck')) for r in entries):
        return None
    if blocked(out, denied):
        return None
    if not out.get('match_key'):
        reasons.append('no_match_identity')
    out.update(rank_evidence(entries,attrs),**deck_evidence(deck),version=version(out.get('client')))
    if out['rank_status']!='recorder_top1000':
        reasons.append(out['rank_status'])
    if out['version']!='37.2.2':
        reasons.append('wrong_or_unknown_client')
    if not out['full_deck']:
        reasons.append('incomplete_or_invalid_deck')
    if not out['barrage']:
        reasons.append('missing_barrage')
    if not out['burn_engine']:
        reasons.append('missing_burn_engine')
    if out['overlap_max']<24:
        reasons.append('overlap_below_24')
    out['recorded_deck']=deck
    out['qualified']=not reasons
    return out


