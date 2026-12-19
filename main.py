"""Start uImmo:  python main.py [--host 0.0.0.0] [--port 8090] [--data DIR] [--demo]"""
import sys

from uimmo.web.app import main

if __name__ == '__main__':
    sys.exit(main())
