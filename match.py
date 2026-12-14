"""Use the unmodified competition engine and sealed submissions in a local worker."""
import json, zipfile, hashlib, os, sys
with zipfile.ZipFile("source.zip") as package:
    for line in package.read("SHA256SUMS").decode().splitlines():
        digest, filename = line.split('  ',1)
        if hashlib.sha256(package.read(filename)).hexdigest()!=digest:
            raise ValueError("Archive validation failed")
    package.extractall("arena")
sys.path.insert(0,os.path.abspath('arena'))
import generals_arena as ga
with open("boards.json",encoding="utf8") as fp:
    boards=json.load(fp)
available={x[:-3] for x in os.listdir('arena/bots') if x.endswith('.py')}
assert len(available)==16 and len(boards)==32

def view():
    obs=g.observation(0)
    obs["winner"]=g.winner
    obs["reason"]=g.reason
    obs["errors"]=errors
    if g.winner is not None:
        obs.update(terrain=g.terrain,owner=g.owner,army=g.army)
    return json.dumps(obs,separators=(',',':'))

def start(player,seed,board,swap):
    global g,ai,errors
    if player not in available or not 0<=board<=len(boards):
        raise ValueError("Unknown player or board")
    data=boards[board-1] if board else None
    g=ga.Game(seed,bool(swap),data)
    ai=ga.make_bot(ga.load_bot_class('arena/bots/'+player+'.py')[0],1,seed)
    errors=0
    return view()

def tick(raw_move):
    global errors
    if g.winner is None:
        try:
            move=ai.move(g.observation(1))
        except Exception:
            errors+=1
            if errors > 4: raise
            move=None
        g.advance(json.loads(raw_move),move)
    return view()

