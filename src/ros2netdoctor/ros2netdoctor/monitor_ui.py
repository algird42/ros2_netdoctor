"""Terminal view for Network Doctor. All ROS calls stay in the main thread."""

import curses
import time

from .monitor import spin

SORTS = ('name', 'hz', 'mbps', 'pubs', 'subs')
TABS = ('TOPICS', 'NODES', 'EVENTS')


def spark(values, width, ascii_only=False):
    values = values[-width:]
    peak = max((x for x in values if x is not None), default=0)
    blocks = '.:-=+*#@' if ascii_only else '▁▂▃▄▅▆▇█'
    return ''.join(' ' if x is None else blocks[round(7 * x / peak) if peak else 0]
                   for x in values).rjust(width)


def number(n, digits=1):
    if n is None:
        return '-'
    return f'{n:.{digits}f}' if n >= 10**-digits or not n else f'<{10**-digits:.{digits}f}'


class View:
    def __init__(self):
        self.tab = self.sort = self.index = 0
        self.query = ''
        self.editing = self.help = False
        self.frozen = None
        self.selected = None

    def rows(self, data):
        if self.tab == 0:
            key = SORTS[self.sort]
            rows = sorted(data['topics'], key=lambda r: r['name'])
            if key != 'name':
                rows.sort(key=lambda r: r[key] if r[key] is not None else -1, reverse=True)
        elif self.tab == 1:
            rows = [dict(name=k, count=v) for k, v in sorted(data['nodes'].items())]
        else:
            rows = [dict(name=f"{e['time']}  {e['kind']:10} {e['text']}") for e in reversed(data['events'])]
        rows = [r for r in rows if self.query.casefold() in r['name'].casefold()]
        if self.selected and self.tab != 2:
            self.index = next((i for i, r in enumerate(rows) if r['name'] == self.selected), self.index)
        self.index = min(max(self.index, 0), max(0, len(rows) - 1))
        self.selected = rows[self.index]['name'] if rows else None
        return rows

    def key(self, key, monitor):
        if self.editing:
            if key in (10, 13, curses.KEY_ENTER, 27):
                self.editing = False
                if key == 27:
                    self.query = ''
            elif key in (8, 127, curses.KEY_BACKSPACE):
                self.query = self.query[:-1]
            elif 32 <= key < 127 and len(self.query) < 100:
                self.query += chr(key)
            self.index = 0
            self.selected = None
        elif key in (ord('q'), curses.KEY_F10):
            return False
        elif key in (ord('?'), curses.KEY_F1):
            self.help = not self.help
        elif self.help:
            self.help = False
        elif key in (ord(' '), ord('p')):
            self.frozen = monitor.snapshot() if self.frozen is None else None
        elif key in (9, ord('e'), ord('t'), ord('n')):
            self.tab = {ord('e'): 2, ord('t'): 0, ord('n'): 1}.get(key, (self.tab + 1) % 3)
            self.index, self.query, self.selected = 0, '', None
        elif key in (ord('/'), curses.KEY_F3):
            self.editing = True
        elif key == 27:
            self.query = ''
        elif key in (ord('s'), curses.KEY_F6):
            self.sort = (self.sort + 1) % len(SORTS)
            self.index, self.selected = 0, None
        elif key in (10, 13, curses.KEY_ENTER) and self.tab == 0 and self.selected and not self.frozen:
            monitor.toggle(self.selected)
        else:
            movement = {curses.KEY_UP: -1, ord('k'): -1, curses.KEY_DOWN: 1, ord('j'): 1,
                        curses.KEY_PPAGE: -10, curses.KEY_NPAGE: 10, curses.KEY_HOME: -100000,
                        curses.KEY_END: 100000}
            if key in movement:
                self.index += movement[key]
                self.selected = None
        return True


def palette():
    attrs = [0] * 8
    if curses.has_colors() and curses.COLORS >= 8 and curses.COLOR_PAIRS >= 8:
        for i, (fg, bg) in enumerate([(0, 6), (2, 0), (6, 0), (3, 0), (1, 0), (0, 2), (7, 4)], 1):
            curses.init_pair(i, fg, bg)
            attrs[i] = curses.color_pair(i)
    else:
        attrs[1] = attrs[6] = attrs[7] = curses.A_REVERSE
    return attrs


def draw(win, view, data, colors):
    height, width = win.getmaxyx()
    width -= 1
    win.erase()

    def line(y, text, color=0, bold=False, fill=False):
        if 0 <= y < height and width > 0:
            text = ''.join(c if c.isprintable() else '?' for c in text)
            win.addnstr(y, 0, text.ljust(width) if fill else text, width,
                        colors[color] | (curses.A_BOLD if bold else 0))

    if height < 14 or width < 63:
        line(0, 'Resize to 64x14 or larger | q quit', 4)
        win.refresh()
        return
    rows = view.rows(data)
    state = 'PAUSED' if view.frozen else 'LIVE'
    line(0, f" NETDOCTOR  {state}  |  Domain {data['domain']}  |  {data['rmw']}  |  {time.strftime('%H:%M:%S')}",
         4 if view.frozen else 1, True, True)
    line(1, f" Nodes {sum(data['nodes'].values())}   Topics {len(data['topics'])}   "
         f"Watch {len(data['watching'])}/16   NIC {data['interface']}   Events {len(data['events'])}", 3)
    if view.help:
        for i, text in enumerate([
                'KEYBOARD', 'Tab   Cycle views    t Topics    n Nodes    e Events',
                'j/k or arrows   Move    PgUp/PgDn   Jump    Home/End',
                'Enter   Toggle a raw subscription on the selected topic',
                's   Sort topics by name / Hz / Mbit/s / publishers / subscribers',
                '/   Filter current view    Enter   Apply    Esc   Clear',
                'Space   Freeze display only; collection continues',
                'Graphs scale independently to their visible peaks.',
                'RX/TX include non-ROS traffic. Hz counts watched topics.',
                'IDLE: no samples    ! QoS mismatch    * Watching    - Unknown',
                '?   Close help    q   Quit']):
            line(i + 2, ' ' + text, 2 if not i else 1, not i)
        win.refresh()
        return
    history = data['history']
    ascii_only = 'utf' not in win.encoding.lower()
    for y, key, label, unit, color in [(2, 'rx', 'RX', 'Mb/s', 2), (3, 'tx', 'TX', 'Mb/s', 3),
                                       (4, 'hz', 'ROS', 'Hz', 4)]:
        values = [point[key] for point in history]
        graph = spark(values, min(120, width - 37), ascii_only)
        peak = max((n for n in values if n is not None), default=None)
        line(y, f' {label:3} [{graph}] {number(values[-1], 2):>8} {unit:<4} max {number(peak, 2)}', color)
    query = ' /' + view.query + ('_' if view.editing else '') if view.query or view.editing else ''
    line(5, f' {TABS[view.tab]}  {view.index + 1 if rows else 0}/{len(rows)}' +
         (f'  sort={SORTS[view.sort]}' if not view.tab else '') + query, 7, True, True)
    name_w = width - 42
    headers = [f"  {'TOPIC':{name_w}} PUB SUB      Hz     Mb/s   AGE s  STATE",
               '  NODE NAME    (instances)', '  TIME      EVENT       DETAIL']
    line(6, headers[view.tab], 1, True, True)
    events = 0 if view.tab == 2 else min(5, (height - 10) // 3)
    capacity = height - 8 - (events + 2 if events else 0)
    start = max(0, min(view.index - capacity // 2, len(rows) - capacity))
    for i, row in enumerate(rows[start:start + capacity], start):
        color = 0
        if view.tab == 0:
            mark = '*' if row['watched'] else ' '
            flag = '!' if row['qos_mismatch'] else ' '
            text = (f"{flag}{mark}{row['name'][:name_w]:{name_w}} {row['pubs']:3} {row['subs']:3} "
                    f"{number(row['hz']):>7} {number(row['mbps'], 3):>8} "
                    f"{number(row['age_s']):>7}  {row['state']}")
            color = {'LIVE': 2, 'NO PUB': 4, 'UNAVAILABLE': 5, 'TYPE': 5}.get(row['state'], 0)
            if row['qos_mismatch']:
                color = 5
        elif view.tab == 1:
            text = f"  {row['name']}  ({row['count']})"
        else:
            text = '  ' + row['name']
        line(7 + i - start, text, 6 if i == view.index else color, False, i == view.index)
    if not rows:
        line(7, '  No matching entries', 4)
    if events:
        y = height - events - 3
        selected = rows[view.index] if rows else None
        detail = selected['name'] if selected else ''
        if selected and view.tab == 0:
            detail += ('  QOS MISMATCH  ' if selected['qos_mismatch'] else '  ') + ', '.join(selected['types'])
        line(y, ' ' + detail, 3)
        line(y + 1, ' EVENT LOG    e expand', 7, True, True)
        for i, e in enumerate(reversed(data['events'][-events:])):
            line(y + 2 + i, ' {time}  {kind:10} {text}'.format(**e),
                 4 if e['kind'] in ('IDLE', 'DROPS', 'NODE-', 'TOPIC-', 'TYPE', 'QOS') else 0)
    line(height - 1, ' q Quit  ? Help  Tab View  / Find  s Sort  Space Pause  Enter Watch', 1, True, True)
    win.refresh()


def interactive(monitor, executor, duration):
    def loop(win):
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        curses.set_escdelay(40)
        win.nodelay(True)
        view = View()
        colors = palette()
        refresh = redraw = 0
        while monitor.node.context.ok():
            now = time.monotonic()
            if duration and now - monitor.start >= duration:
                break
            if now >= refresh:
                monitor.refresh()
                refresh = now + 1
                redraw = 0
            if now >= redraw:
                draw(win, view, view.frozen or monitor.snapshot(), colors)
                redraw = now + 0.5
            key = win.getch()
            if key != -1:
                if not view.key(key, monitor):
                    break
                redraw = 0
            spin(executor, time.monotonic() + (0.005 if key != -1 else 0.05))

    try:
        curses.wrapper(loop)
    except curses.error as exc:
        raise RuntimeError('Terminal unavailable. Check TERM or use --json.') from exc
