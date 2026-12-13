"""Check exact file bytes and run one game step for each entrant. Offline."""
from pathlib import Path
from hashlib import sha256
import sys
ROOT = Path(__file__).resolve().parent
def check():
    files = (ROOT/'SHA256SUMS').read_text(encoding='utf8').splitlines()
    checked = set()
    for record in files:
        digest, name = record.split('  ',1)
        if sha256((ROOT/name).read_bytes()).hexdigest()!=digest:
            sys.exit('SHA-256 mismatch: '+name)
        checked.add(name)
    bots = {p.relative_to(ROOT).as_posix() for p in (ROOT/'bots').glob('*.py')}
    if len(bots)!=16 or checked != bots | {'generals_arena.py'}:
        sys.exit('Expected 16 players and the arena.')
    import generals_arena as game
    for name in sorted(bots):
        bot = game.make_bot(game.load_bot_class(str(ROOT/name))[0],1,7)
        board = game.Game(7)
        for step in range(20):
            board.advance(None,bot.move(board.observation(1)))
        print('OK',name)
    print('16/16 bots verified')
if __name__=='__main__':
    check()

