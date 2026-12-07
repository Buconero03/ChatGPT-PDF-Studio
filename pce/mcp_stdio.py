"""MCP JSON-RPC over stdio: one UTF-8 JSON message per line."""
import json
import os
import sys
from .store import Store
from .tools import jsonrpc


def main():
    root=os.environ.get('PCE_HOME','pce_data')
    store=Store(root)
    for line in sys.stdin:
        if not line.strip():continue
        try:
            response=jsonrpc(store,json.loads(line))
        except (ValueError,TypeError):
            response={'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Parse error'}}
        if response is not None:
            sys.stdout.write(json.dumps(response,ensure_ascii=False,separators=(',',':'))+'\n')
            sys.stdout.flush()


if __name__=='__main__':main()
