from pathlib import Path
import hashlib, json, os, re, secrets, urllib.request, gzip
HERE=Path(__file__).resolve().parent
BASE={r['file']:r for r in json.loads((HERE/'r1-baseline.json').read_text('utf-8-sig'))}
DOMAIN='https://racecontrol.b404ldc.fr'
RAW='https://raw.githubusercontent.com/thecrow24fr/b404-racecontrol/f147dbc5e0f40afe97c6917738a12de9f89060f1/responsive-public-release/files/'
UAS={'release':'B404 verified static release','browser':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'}
def get(url,ua):
 request=urllib.request.Request(url+('?b404_verify='+secrets.token_hex(8)),headers={'User-Agent':ua,'Cache-Control':'no-cache','Accept-Encoding':'identity'})
 with urllib.request.urlopen(request,timeout=18) as res:
  return res.read(10_000_000),res.headers

def sha(b):return hashlib.sha256(b).hexdigest()
def refs(b):return set(re.findall(rb'/_next/static/[^\s\"\'<>\\]+\.(?:js|css)',b))
def normalized(b):
 b=re.sub(rb'<script\b[^>]*\bsrc=[\"\']/cdn-cgi/[^\"\']+[\"\'][^>]*>\s*</script>',b'',b,flags=re.I)
 return b

def classify(body,expected,h):
 if sha(body)==sha(expected):return 'exact'
 if h.get('Content-Encoding','').lower()=='gzip':
  try:
   if sha(gzip.decompress(body))==sha(expected):return 'gzip-exact'
  except Exception:pass
 if normalized(body)==normalized(expected):return 'cf-script-only'
 if refs(expected) and refs(expected)==refs(body) and b'B404' in body:return 'same-refs'
 if b'cf-chl' in body or b'Just a moment' in body:return 'challenge'
 return 'different'
results=[];assets=set()
for tag,rel in [('root','index.html'),('live','live-timing/index.html')]:
 expected,_=get(RAW+rel,UAS['release'])
 if sha(expected)!=BASE[rel]['sha256']:raise RuntimeError('reference mismatch')
 assets.update(x.decode().lstrip('/') for x in refs(expected))
 for mode,ua in UAS.items():
  try:
   body,h=get(DOMAIN+('/' if tag=='root' else '/live-timing/'),ua);kind=classify(body,expected,h)
   row={'tag':tag,'mode':mode,'class':kind,'length':len(body),'expected_length':len(expected),'sha256':sha(body),'headers':{k:h.get(k) for k in ('Content-Type','Content-Encoding','CF-Cache-Status','Vary','Server')}}
  except Exception:row={'tag':tag,'mode':mode,'class':'http-failed'}
  results.append(row)
exact=0;attempted=0
for rel in sorted(assets):
 if rel not in BASE:continue
 attempted+=1
 try:
  body,_=get(DOMAIN+'/'+rel,UAS['release'])
  if sha(body)==BASE[rel]['sha256']:exact+=1
 except Exception:pass
out=Path(os.environ['RUNNER_TEMP'])/'edge-proof.json';out.write_text(json.dumps({'pages':results,'assets_exact':exact,'assets_expected':attempted}),encoding='utf-8')
name='r2-edge-'+'-'.join(x['tag']+'-'+x['mode']+'-'+x['class'] for x in results)+f'-assets-{exact}-of-{attempted}'
with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf-8') as f:f.write('edge_status='+name+'\n')
