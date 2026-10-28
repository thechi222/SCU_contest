"""Fixed Notebook surface. No login/token/API forwarding or arbitrary targets."""
import re
from urllib.parse import parse_qsl, unquote, urlsplit

UUID = r'[a-f0-9-]{36}'


def valid_route(method, raw_path, query, *, websocket=False):
    try:
        raw = raw_path.decode('ascii')
        path = unquote(raw,encoding='utf-8',errors='strict')
        if (len(raw)>2048 or not raw.startswith('/') or raw.startswith('//')
                or re.search(r'%2f|%5c',raw,re.I) or '%' in path or '\\' in path
                or any(ord(c)<32 or ord(c)==127 for c in path)
                or any(x in ('.','..') for x in path.split('/'))):
            return False
        pairs = parse_qsl(query.decode('ascii'),keep_blank_values=True,strict_parsing=True,max_num_fields=12) if query else []
        keys = [key for key,value in pairs]
        if (len(query)>2048 or len(set(keys))!=len(keys)
                or any(k not in {'v','content','type','format','hash','download','session_id','_xsrf','reset','clone'} for k in keys)
                or any(len(v)>256 or any(ord(c)<32 for c in v) for _,v in pairs)):
            return False
        if websocket:
            return method=='GET' and re.fullmatch('/api/kernels/'+UUID+'/channels',path) is not None
        if method not in {'GET','HEAD','POST','PUT','PATCH','DELETE'}:
            return False
        if method in {'GET','HEAD'} and (path in {'/','/lab','/api','/api/status','/api/me','/api/kernelspecs'}
                or re.fullmatch(r'/(static|lab/extensions|files)/.+',path)
                or re.fullmatch(r'/lab/(tree|workspaces)/.+',path)):
            return True
        if re.fullmatch(r'/api/contents(?:/.*)?',path):
            return method in {'GET','HEAD','PUT','PATCH','DELETE','POST'}
        if re.fullmatch(r'/api/(kernels|sessions)(?:/'+UUID+')?',path):
            return method in {'GET','HEAD','POST','PATCH','DELETE'}
        if re.fullmatch(r'/api/kernels/'+UUID+r'/(interrupt|restart)',path):
            return method=='POST'
        if re.fullmatch(r'/lab/api/(settings|workspaces)(?:/[^\s]*)?',path):
            return method in {'GET','HEAD','PUT','DELETE'}
        if re.fullmatch(r'/lab/api/(themes|translations)/[^\s]*',path):
            return method in {'GET','HEAD'}
        if re.fullmatch(r'/api/config/(common|notebook|tree)',path):
            return method in {'GET','HEAD'}
        return False
    except (ValueError,UnicodeError,TypeError):
        return False


def upstream_headers(browser, token, origin):
    result = {'Authorization':'token '+token,'Host':urlsplit(origin).netloc,'Origin':origin,
              'Accept-Encoding':'identity'}
    for name in ('accept','accept-language','content-type','if-none-match','if-modified-since','range'):
        if name in browser:
            result[name] = browser[name]
    return result
