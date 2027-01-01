"""One-shot publish of the exactly reviewed public static artifact. Fail closed; no secret logging."""
from __future__ import annotations
import errno,base64,hashlib,hmac,json,logging,os,posixpath,re,secrets,socket,stat,sys,time,urllib.parse,urllib.request
from pathlib import Path,PurePosixPath
import paramiko
logging.getLogger('paramiko').setLevel(logging.CRITICAL)
EXPECTED={'ssh-ed25519':'SHA256:DTQYo+GOA5ncfUmCJVivj459wuB7bSFU66FLvYhys+I','ssh-rsa':'SHA256:AdKMfMMQQlEpZh8zzHdmJ1I0iU+cmGOpjWik+w2K2OI'}
HOSTS={'ftp.cluster129.hosting.ovh.net','ssh.cluster129.hosting.ovh.net'}
DOMAIN='https://racecontrol.b404ldc.fr'
PAGES={'live-timing/index.html'}; BASELINE_PAGES={'index.html','live-timing/index.html'}
HERE=Path(__file__).resolve().parent; ROOT=HERE/'files'; BACKUP=Path(os.environ.get('RUNNER_TEMP','.') )/'b404-responsive-r2-public-backup'; MANIFEST=HERE/'manifest.json'
TOKEN=secrets.token_hex(8)
FULL=json.loads((HERE/'full-manifest.json').read_text('utf-8-sig')); BASE={x['file']:x for x in json.loads((HERE/'r1-baseline.json').read_text('utf-8-sig'))}
STAGE='initial'; CHANGED=[]; NEW=[]; TEMP=set(); CREATED_DIRS=[]
def sha_bytes(b):return hashlib.sha256(b).hexdigest()
def sha_file(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
 return h.hexdigest()
def remote_sha(sftp,p):
 h=hashlib.sha256()
 with sftp.open(p,'rb') as f:
  size=sftp.stat(p).st_size
  if size>262144:f.prefetch(file_size=size,max_concurrent_requests=32)
  for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
 return h.hexdigest()
def safe_rel(s):
 if not isinstance(s,str) or '\\' in s or '\x00' in s:raise ValueError('bad path')
 p=PurePosixPath(s)
 if p.is_absolute() or any(x in ('.','..') for x in p.parts) or str(p)!=s or not p.parts:raise ValueError('bad path')
 if not (s in {'index.html','index.txt','favicon.ico'} or s.startswith('live-timing/') or s.startswith('_next/static/') or s.startswith('__next.') or s.startswith('videos/') or s.startswith('cars/')):raise ValueError('outside approved scope')
 if p.suffix.lower() not in {'.html','.txt','.js','.css','.woff2','.woff','.png','.jpg','.jpeg','.svg','.ico','.webp','.mp4','.json'}:raise ValueError('outside public static formats')
 return p
def manifest():
 rows=json.loads(MANIFEST.read_text('utf-8-sig'))
 if not isinstance(rows,list) or len(rows)!=10 or sum(x['bytes'] for x in rows)!=229874:raise ValueError('manifest exact scope')
 seen=set()
 for x in rows:
  if set(x)!={'file','sha256','bytes'}:raise ValueError('manifest schema')
  p=safe_rel(x['file']);f=ROOT.joinpath(*p.parts)
  if not x['file'].startswith(('live-timing/','_next/static/')):raise ValueError('R2 delta outside scope')
  if x['file'] in seen or f.is_symlink() or not f.is_file() or f.stat().st_size!=x['bytes'] or sha_file(f)!=x['sha256']:raise ValueError('manifest integrity')
  seen.add(x['file'])
 if not PAGES<=seen or {p.relative_to(ROOT).as_posix() for p in ROOT.rglob('*') if p.is_file()}!=seen:raise ValueError('manifest exact scope')
 return rows
def env():
 x={n:os.environ.get(n,'').strip() if n not in ('OVH_PASSWORD',) else os.environ.get(n,'') for n in ('OVH_HOST','OVH_PORT','OVH_USERNAME','OVH_PASSWORD','OVH_TARGET_DIR')}
 if x['OVH_HOST'].lower() not in HOSTS or x['OVH_PORT']!='22' or not x['OVH_USERNAME'] or not x['OVH_PASSWORD']:raise ValueError('configured destination not verified')
 root=x['OVH_TARGET_DIR'].rstrip('/');x['OVH_TARGET_DIR']=root;parts=PurePosixPath(root).parts
 if not root.startswith('/') or root=='/' or any(p in ('.','..') for p in parts) or str(PurePosixPath(root))!=root:raise ValueError('target root unsafe')
 return x
def exists(sftp,p):
 try:return sftp.lstat(p)
 except OSError as e:
  if e.errno==errno.ENOENT:return None
  raise
def require_dir(sftp,p):
 a=exists(sftp,p)
 if a is None or not stat.S_ISDIR(a.st_mode):raise ValueError('target directory not attested')
def path_for(root,rel):return posixpath.join(root,*safe_rel(rel).parts)
def check_parents(sftp,root,rel,create=False):
 curr=root
 for part in safe_rel(rel).parts[:-1]:
  curr=posixpath.join(curr,part);a=exists(sftp,curr)
  if a is None:
   if not create:return False
   sftp.mkdir(curr);CREATED_DIRS.append(curr);a=exists(sftp,curr)
  if a is None or not stat.S_ISDIR(a.st_mode):raise ValueError('parent not regular directory')
 return True
def checked_file(sftp,root,rel):
 if not check_parents(sftp,root,rel):return None
 p=path_for(root,rel);a=exists(sftp,p)
 if a is not None and not stat.S_ISREG(a.st_mode):raise ValueError('nonregular target')
 return a
def check_target(sftp,root):
 require_dir(sftp,root);require_dir(sftp,posixpath.join(root,'api'))
 for rel,marker in [('index.html',b'RaceControl'),('live-timing/index.html',b'Live Timing')]:
  a=checked_file(sftp,root,rel)
  if a is None or not 1000<a.st_size<5_000_000:raise ValueError('required public page absent')
  with sftp.open(path_for(root,rel),'rb') as f:body=f.read()
  if marker not in body or b'B404' not in body:raise ValueError('public page identity failed')
 # Existing target root must be exactly the website's currently served content (asset references may include edge transforms).
 for rel in sorted(BASELINE_PAGES):
  expected=BASE[rel]['sha256']
  with sftp.open(path_for(root,rel),'rb') as f:remote=f.read()
  if sha_bytes(remote)!=expected:raise ValueError('R1 remote baseline no longer exact')
  public=http_get(page_url(rel))
  if not page_attested(remote,public,rel):raise ValueError('R1 public page graph differs')
  verify_refs(remote,BASE)

def page_url(rel):return DOMAIN+('/' if rel=='index.html' else '/live-timing/')
def http_get(url):
 req=urllib.request.Request(url+('?' if '?' not in url else '&')+'b404_verify='+TOKEN+secrets.token_hex(4),headers={'User-Agent':'B404 verified static release','Cache-Control':'no-cache','Accept-Encoding':'identity'})
 with urllib.request.urlopen(req,timeout=18) as res:
  if res.status!=200:raise ValueError('public status')
  return res.read(10_000_000)
def resource_refs(data):return set(re.findall(rb'/_next/static/[^\s"\'<>\\]+\.(?:js|css)',data))
def page_attested(expected,public,rel):
 # The previously observed edge representation changes HTML bytes only. Remote SHA is exact;
 # insist on identical complete JS/CSS graph and page-specific markers, then hash every asset.
 refs=resource_refs(expected);got=resource_refs(public)
 markers=(b'B404',b'RaceControl',b'Contact') if rel=='index.html' else (b'B404',b'Live Timing',b'racecontrol-main-menu')
 return bool(refs) and refs==got and all(m in expected and m in public for m in markers)
def verify_refs(expected,manifest_by_name):
 for raw in sorted(resource_refs(expected)):
  rel=raw.decode('ascii').lstrip('/');safe_rel(rel)
  if rel not in manifest_by_name or sha_bytes(http_get(DOMAIN+'/'+urllib.parse.quote(rel,safe='/')))!=manifest_by_name[rel]['sha256']:raise ValueError('public asset hash mismatch')

def backup_all(sftp,root,rows):
 BACKUP.mkdir(exist_ok=False);records=[]
 for x in rows:
  rel=x['file'];r=checked_file(sftp,root,rel);rec={'file':rel,'existed':r is not None,'old_sha256':None}
  if r is not None:
   if r.st_size>100_000_000:raise ValueError('backup bound')
   dest=BACKUP.joinpath(*safe_rel(rel).parts);dest.parent.mkdir(parents=True,exist_ok=True);sftp.get(path_for(root,rel),str(dest),max_concurrent_prefetch_requests=32);rec['old_sha256']=sha_file(dest)
   if dest.stat().st_size!=r.st_size or remote_sha(sftp,path_for(root,rel))!=rec['old_sha256']:raise ValueError('backup changed')
  records.append(rec)
 (BACKUP/'backup-manifest.json').write_text(json.dumps(records,indent=2),'utf-8');(BACKUP/'BACKUP_COMPLETE').write_text('Public static target files only. No credentials.','utf-8')
 if os.environ.get('GITHUB_OUTPUT'):
  with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf-8') as out:out.write('backup_complete=true\n')
 return {x['file']:x for x in records}
def temp_path(p):return posixpath.join(posixpath.dirname(p),'.b404-responsive-'+TOKEN+'-'+posixpath.basename(p)+'.tmp')
def put_temp(sftp,p,src,expected):
 tmp=temp_path(p)
 if exists(sftp,tmp) is not None:raise ValueError('temp collision')
 TEMP.add(tmp)
 # Exclusive creation; write only a transient file in the exact destination directory.
 with src.open('rb') as f,sftp.open(tmp,'wbx') as out:
  for chunk in iter(lambda:f.read(1024*1024),b''):out.write(chunk)
 if remote_sha(sftp,tmp)!=expected:raise ValueError('temp hash mismatch')
 return tmp
def test_atomic(sftp,root):
 a=posixpath.join(root,'.b404-responsive-'+TOKEN+'-probeA');b=posixpath.join(root,'.b404-responsive-'+TOKEN+'-probeB')
 for p,val in ((a,b'B404-A'),(b,b'B404-B')):
  if exists(sftp,p) is not None:raise ValueError('probe exists')
  TEMP.add(p)
  with sftp.open(p,'wbx') as out:out.write(val)
 sftp.posix_rename(a,b);TEMP.discard(a)
 with sftp.open(b,'rb') as f:
  if f.read()!=b'B404-A':raise ValueError('atomic replace unsupported')
 sftp.remove(b);TEMP.discard(b)
def order(rows):return sorted(rows,key=lambda x:(2 if x['file'] in PAGES else 1 if x['file'].endswith('.txt') else 0,x['file']))
def upload(sftp,root,rows,backup):
 for x in order(rows):
  rel=x['file'];p=path_for(root,rel);old=backup[rel];current=checked_file(sftp,root,rel)
  if old['existed']:
   if current is None or remote_sha(sftp,p)!=old['old_sha256']:raise ValueError('target changed after backup')
   if old['old_sha256']==x['sha256']:continue
   if rel.startswith('_next/static/'):raise ValueError('hashed asset collision')
   if rel not in BASE or old['old_sha256']!=BASE[rel]['sha256']:raise ValueError('R1 target SHA changed')
  elif current is not None:raise ValueError('new target appeared')
  check_parents(sftp,root,rel,create=True);tmp=put_temp(sftp,p,ROOT.joinpath(*safe_rel(rel).parts),x['sha256'])
  # Record before rename so even ambiguous connection failure can be examined on rollback.
  (CHANGED if old['existed'] else NEW).append(rel)
  sftp.posix_rename(tmp,p);TEMP.discard(tmp)
  if remote_sha(sftp,p)!=x['sha256']:raise ValueError('uploaded hash mismatch')
def cleanup_temp(sftp):
 for p in list(TEMP):
  try:
   a=exists(sftp,p)
   if a is not None and stat.S_ISREG(a.st_mode):sftp.remove(p)
   TEMP.discard(p)
  except Exception:pass
def rollback(sftp,root,backup,rows):
 by_name={x['file']:x for x in rows};fail=0
 # Restore overwritten public entries only; newly added hashed assets stay harmless/additive.
 for rel in reversed(CHANGED):
  try:
   p=path_for(root,rel);old=backup[rel]['old_sha256'];actual=remote_sha(sftp,p)
   if actual==old:continue
   if actual!=by_name[rel]['sha256']:raise ValueError('changed by another writer')
   tmp=put_temp(sftp,p,BACKUP.joinpath(*safe_rel(rel).parts),old);sftp.posix_rename(tmp,p);TEMP.discard(tmp)
   if remote_sha(sftp,p)!=old:raise ValueError('rollback SHA')
  except Exception:fail+=1
 cleanup_temp(sftp);return fail==0
def verify_public(sftp,root):
 with sftp.open(path_for(root,'index.html'),'rb') as f:root_html=f.read()
 if sha_bytes(root_html)!=BASE['index.html']['sha256'] or not page_attested(root_html,http_get(page_url('index.html')),'index.html'):return False
 verify_refs(root_html,BASE)
 merged={**BASE,**{x['file']:x for x in FULL}}
 for x in FULL:
  rel=x['file'];safe_rel(rel);url=page_url(rel) if rel in PAGES else DOMAIN+'/'+urllib.parse.quote(rel,safe='/');body=http_get(url)
  if rel in PAGES:
   expected=ROOT.joinpath(*safe_rel(rel).parts).read_bytes()
   if sha_bytes(expected)!=x['sha256'] or not page_attested(expected,body,rel):return False
   verify_refs(expected,merged)
  elif sha_bytes(body)!=x['sha256']:return False
 req=urllib.request.Request('https://api.b404ldc.fr/api/public/live-timing/s20_vm',headers={'User-Agent':'B404 verified static release'})
 with urllib.request.urlopen(req,timeout=15) as res:status=json.load(res)
 return status.get('success') is True and status.get('degraded') is not True
def main():
 global STAGE
 rows=manifest();cfg=env();STAGE='host_key_verification';sock=socket.create_connection((cfg['OVH_HOST'],22),timeout=15);transport=paramiko.Transport(sock);transport.banner_timeout=20;transport.auth_timeout=20;sftp=None;backup=None
 try:
  transport.start_client(timeout=20);key=transport.get_remote_server_key();finger='SHA256:'+base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode('ascii').rstrip('=')
  if not hmac.compare_digest(EXPECTED.get(key.get_name(),''),finger):raise ValueError('official host key mismatch')
  print('Official SSH host key verified before authentication.',flush=True);STAGE='authentication';transport.auth_password(cfg['OVH_USERNAME'],cfg['OVH_PASSWORD']);
  if not transport.is_authenticated():raise ValueError('authentication failed')
  sftp=paramiko.SFTPClient.from_transport(transport);sftp.get_channel().settimeout(60);transport.set_keepalive(15);root=cfg['OVH_TARGET_DIR'];STAGE='target_attestation';check_target(sftp,root);STAGE='backup';backup=backup_all(sftp,root,rows);print('Target public HTTPS attested; complete targeted backup verified.',flush=True);STAGE='atomic_preflight';test_atomic(sftp,root);STAGE='upload';upload(sftp,root,rows,backup);STAGE='remote_hash_verification'
  for x in rows:
   if remote_sha(sftp,path_for(root,x['file']))!=x['sha256']:raise ValueError('final remote hash')
  STAGE='public_verification';ok=False
  for _ in range(5):
   try:ok=verify_public(sftp,root)
   except Exception:ok=False
   if ok:break
   time.sleep(8)
  if not ok:raise ValueError('public verification failed')
  print(f'RELEASE VERIFIED: {len(rows)} exact SHA, {len(CHANGED)} replaced, {len(NEW)} added, public pages and S20 healthy.');return 0
 except Exception:
  print('FAIL CLOSED: stage='+STAGE)
  if sftp is not None:
   if backup is not None and CHANGED:
    print('ROLLBACK '+('verified' if rollback(sftp,cfg['OVH_TARGET_DIR'],backup,rows) else 'incomplete; manual recovery required'))
   else:cleanup_temp(sftp)
  return 1
 finally:
  if sftp is not None:sftp.close()
  transport.close()
if __name__=='__main__':
 try:code=main()
 except Exception:
  print('FAIL CLOSED: stage='+STAGE);code=1
 finally:
  allowed={'initial','host_key_verification','authentication','target_attestation','backup','atomic_preflight','upload','remote_hash_verification','public_verification'}
  tag=STAGE if STAGE in allowed else 'unexpected'
  if os.environ.get('GITHUB_OUTPUT'):
   with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf-8') as out:out.write('diagnostic_stage='+tag+'\n')
  if os.environ.get('RUNNER_TEMP'):
   p=Path(os.environ['RUNNER_TEMP'])/'b404-r2-publish-status';p.mkdir(exist_ok=True);(p/'stage.json').write_text(json.dumps({'stage':tag,'success':code==0}),encoding='utf-8')
 raise SystemExit(code)
