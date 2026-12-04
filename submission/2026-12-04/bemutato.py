#!/usr/bin/env python3
"""A beadási csomag történeti bemutatója; csak a demo/ könyvtárat szolgálja ki."""
import argparse
import functools
import http.server
import os
import shutil
from pathlib import Path

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--live', action='store_true', help='Élő adatok és helyi AI; Node 22+ és internet szükséges')
    args = parser.parse_args()
    if args.live:
        node=os.environ.get('PM25_NODE_BIN') or shutil.which('node')
        server=Path(__file__).resolve().parent/'live/scripts/serve.mjs'
        if not node or not server.is_file():parser.error('Az élő módhoz Node 22+ és a teljes beadási csomag szükséges. A történeti módhoz hagyd el a --live kapcsolót.')
        os.environ['PM25_PORT']=str(args.port)
        print('Élő helyi mód: EEA + időjárás + rögzített TCN. Az ideiglenes eredmények a szerver leállításakor törlődnek.',flush=True)
        os.execv(node,[node,str(server)])
    root = Path(__file__).resolve().parent / 'demo'
    if not (root / 'index.html').is_file():
        parser.error('A demo/ könyvtár hiányzik. A teljes ZIP-et csomagold ki.')
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    try:
        with http.server.ThreadingHTTPServer(('127.0.0.1', args.port), handler) as server:
            print(f'PM2.5 Atlas – történeti bemutató: http://127.0.0.1:{args.port}/', flush=True)
            print('8 állomás, 24 archivált előrejelzés. Leállítás: Ctrl+C.', flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        parser.exit(1, f'Nem indítható a szerver: {exc}. Próbáld: --port 8767\n')

if __name__ == '__main__':
    main()
