import hashlib,json,os,pathlib,re,subprocess,time,urllib.request,urllib.parse
from concurrent.futures import ThreadPoolExecutor


REQUIRED_CDNS = 10
CDN_HOSTS = (
    'ghfast.top', 'gh-proxy.com', 'ghproxy.net', 'gh.llkk.cc',
    'ghp.keleyaa.com', 'gh.monlor.com', 'gh.jasonzeng.dev', 'gh.3w.pm',
    'gh-proxy.org', 'v6.gh-proxy.com', 'v6.gh-proxy.org',
    'github.moeyy.xyz', 'ghproxy.cc', 'hub.gitmirror.com', 'cors.isteed.cc',
    'gh-proxy.net', 'ghproxy.cfd', 'ghproxy.homeboyc.cn', 'gh.xxooo.cf',
    'gitproxy.click', 'ghp.ci', 'ghfile.geekbang.fun', 'gh.api.99988866.xyz',
    'gh.ddlc.top', 'ghproxy.markxu.icu',
    'gh.sixyin.com', 'gh.404cafe.fun', 'gh.noki.eu.org', 'gh.noki.icu',
    'edgeone.gh-proxy.org', 'hk.gh-proxy.org', 'cdn.gh-proxy.org',
    'hk.gh-proxy.com', 'fastgit.cc', 'githubproxy.gohj99.site',
)


def cdn_candidates(official, sha):
    yield from (f'https://{host}/{official}' for host in CDN_HOSTS)
    yield f'https://ghproxy.vip/{official}?sha={sha}'
    yield 'https://xget.xi-xu.me/gh' + urllib.parse.urlparse(official).path

def download_verified(url,expected_sha,expected_size):
    if urllib.parse.urlparse(url).scheme!='https': raise ValueError('HTTPS required')
    class HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,req,fp,code,msg,headers,newurl):
            if urllib.parse.urlparse(newurl).scheme!='https': raise ValueError('Non-HTTPS redirect')
            return super().redirect_request(req,fp,code,msg,headers,newurl)
    opener=urllib.request.build_opener(HttpsOnlyRedirect())
    headers={'User-Agent':'OPLUSBox-release-validator','Accept-Encoding':'identity'}
    with opener.open(urllib.request.Request(url,headers=headers),timeout=30) as response:
        if response.status != 200 or response.headers.get_content_type() in {'text/html','application/xhtml+xml'}:
            return False
        digest=hashlib.sha256(); total=0
        while True:
            block=response.read(1024*1024)
            if not block: break
            total+=len(block)
            if total>expected_size: raise ValueError('Oversize CDN response')
            digest.update(block)
        return total==expected_size and digest.hexdigest()==expected_sha


def pick_cdns(official, sha, size):
    def benchmark(url):
        host=urllib.parse.urlparse(url).hostname
        start=time.monotonic()
        try:
            valid=download_verified(url,sha,size)
        except Exception as error:
            print(f'CDN unavailable: {host}: {type(error).__name__}',flush=True)
            return None
        elapsed=time.monotonic()-start
        if not valid:
            print(f'CDN rejected: {host}: response, size, or SHA-256 mismatch',flush=True)
            return None
        print(f'CDN verified: {host} {elapsed:.3f}s {size} bytes {sha}',flush=True)
        return elapsed,url

    with ThreadPoolExecutor(max_workers=12) as pool:
        results=sorted(result for result in pool.map(benchmark,cdn_candidates(official,sha)) if result is not None)
    hosts={urllib.parse.urlparse(official).hostname}
    selected=[]
    for _,url in results:
        host=urllib.parse.urlparse(url).hostname
        if not host or host in hosts:
            continue
        hosts.add(host)
        selected.append(url)
        if len(selected)==REQUIRED_CDNS:
            break
    if len(selected)<REQUIRED_CDNS:
        raise RuntimeError(f'Only {len(selected)}/{REQUIRED_CDNS} distinct CDNs verified; previous manifest preserved')
    print('Selected CDNs: '+', '.join(urllib.parse.urlparse(url).hostname for url in selected),flush=True)
    return selected


def main():
    event=json.loads(pathlib.Path(os.environ['GITHUB_EVENT_PATH']).read_text())
    release=event['release']; channel='beta' if release['prerelease'] else 'stable'
    assets=[a for a in release['assets'] if a['name'].endswith('.apk')]
    assert len(assets)==1
    apk=pathlib.Path('release.apk')
    aapt=sorted(pathlib.Path(os.environ['ANDROID_HOME'],'build-tools').glob('*/aapt2'))[-1]
    badging=subprocess.check_output([str(aapt),'dump','badging',str(apk)],text=True)
    identity=re.search(r"^package: name='([^']+)' versionCode='(\d+)' versionName='([^']+)'",badging,re.M)
    assert identity and identity[1]=='com.daxiaamu.oplusbox'
    code=int(identity[2]); name=identity[3]; assert release['tag_name'].removeprefix('v')==name
    assert ('beta' in name.lower())==(channel=='beta'), 'APK versionName must match release channel'
    sha=hashlib.sha256(apk.read_bytes()).hexdigest(); size=apk.stat().st_size
    policy=json.loads(pathlib.Path(f'update/policy-{channel}.json').read_text(encoding='utf-8-sig'))
    forced=policy['maxForcedVersionCode']; revision=policy['policyRevision']
    assert type(forced)==int and type(revision)==int and 0<=forced<code and revision>0 and policy['reason']
    target=pathlib.Path('update/update-series2-beta.json' if channel=='beta' else 'update/update-series2.json')
    if target.exists():
        previous=json.loads(target.read_text()); assert revision>previous['policyRevision'] and code>previous['versionCode']
    official=assets[0]['browser_download_url']; assert urllib.parse.urlparse(official).hostname=='github.com'
    good=pick_cdns(official,sha,size)+[official]
    data=dict(schemaVersion=1,channel=channel,versionCode=code,versionName=name,publishedAt=release['published_at'],changelog=release.get('body') or '',maxForcedVersionCode=forced,policyRevision=revision,url=good[0],urls=good,sha256=sha,size=size,releaseUrl=release['html_url'],policyReason=policy['reason'])
    temporary=target.with_suffix('.tmp');temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');temporary.replace(target)
if __name__=='__main__':main()
