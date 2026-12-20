"""Compile the Android application and tests on CodeBuild without Gradle. No private key is used here."""
import base64
import concurrent.futures
import hashlib
import json
import lzma
import os
from pathlib import Path
import shutil
import subprocess
import time
import urllib.request
import zipfile
import boto3

cache = Path('downloads')
cache.mkdir(exist_ok=True)
def download(entry):
    name, url, digest = entry
    path = cache / name
    for attempt in range(3):
        try:
            if not path.exists():
                with urllib.request.urlopen(url, timeout=100) as r:
                    data = r.read()
                if digest and hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError('checksum mismatch for '+name)
                path.write_bytes(data)
            return path
        except Exception as exc:
            if attempt == 2:
                raise RuntimeError('download failed '+url) from exc
            time.sleep(2)

def run(*args):
    print('Running', str(args[0]), flush=True)
    subprocess.run([str(a) for a in args], check=True)

lock = json.loads(Path('deps.json').read_text())
with concurrent.futures.ThreadPoolExecutor(6) as pool:
    list(pool.map(download, [(d['name'],d['url'],d['sha256']) for d in lock]))
    list(pool.map(download,[('platform.zip','https://dl.google.com/android/repository/platform-35_r02.zip',None),
                            ('tools.zip','https://dl.google.com/android/repository/build-tools_r35_linux.zip',None)]))
for name in ('tools','platform'):
    run('unzip','-q',cache/(name+'.zip'),'-d',name)
android = next(Path('platform').glob('*/android.jar'))
tools = next(Path('tools').glob('*/d8')).parent
lib = [Path('R.jar')]
library_res = Path('library-res')
compiler, tests = [], []
for d in lock:
    p=cache/d['name']
    if d['scope']=='d8':
        d8=p
    elif d['scope']=='compiler':
        compiler.append(p)
    elif d['scope']=='test':
        tests.append(p)
    elif p.suffix=='.aar':
        with zipfile.ZipFile(p) as z:
            for name in z.namelist():
                if name.startswith(('res/drawable','res/layout','res/color')) and not name.endswith('/'):
                    z.extract(name, library_res)
            if 'classes.jar' in z.namelist():
                q=p.with_suffix('.jar')
                q.write_bytes(z.read('classes.jar'))
                lib.append(q)
    else:
        lib.append(p)
def cp(files):
    return os.pathsep.join(map(str,files))
aapt2 = tools/'aapt2'
recording_demo='DEMO_CAPTURE = true;' in Path('BuildConfig.java').read_text()
package_args=['--rename-manifest-package','org.saans.check.demo'] if recording_demo else []
run(aapt2,'compile','--dir',library_res/'res','-o','library.zip')
run(aapt2,'compile','--dir','res','-o','app-res.zip')
run(aapt2,'link','-I',android,'--manifest','AndroidManifest.xml','--stable-ids','stableIds.txt',
    *package_args,
    '--java','generated','-o','linked.ap_','values.zip','library.zip','-R','app-res.zip','--auto-add-overlay')
run('javac','--release','17','-d','app','BuildConfig.java',*Path('generated').rglob('R.java'))
compiler_command = ['java','-Xmx2800m','-cp',cp(compiler+lib),'org.jetbrains.kotlin.cli.jvm.K2JVMCompiler',
                    '-no-stdlib','-no-reflect','-jvm-target','17']
plugin=next(cache.glob('kotlin-compose-compiler-plugin-embeddable-*.jar'))
run(*compiler_command,'-Xplugin='+str(plugin),'-classpath',cp([android,'app']+lib),'-d','app',*Path('main').rglob('*.kt'))
run(*compiler_command,'-Xfriend-paths=app','-classpath',cp([android,'app']+lib+tests),'-d','tests',*Path('test').rglob('*.kt'))
test_classes = [
    '.'.join(p.relative_to('tests').with_suffix('').parts)
    for p in sorted(Path('tests').rglob('*Test.class')) if '$' not in p.name
]
if not test_classes:
    raise RuntimeError('No Android JVM tests were compiled')
run('java','-cp',cp(['tests','app',android]+lib+tests),'org.junit.runner.JUnitCore',*test_classes)
run('jar','cf','app.jar','-C','app','.')
Path('dex').mkdir()
run('java','-cp',d8,'com.android.tools.r8.D8','--version')
run('java','-Xmx5g','-cp',d8,'com.android.tools.r8.D8','--release' if recording_demo else '--debug','--min-api','31','--lib',android,'--output','dex', 'app.jar',*lib)
with zipfile.ZipFile('resources.zip') as res, zipfile.ZipFile('package.apk','w') as apk:
    with zipfile.ZipFile('linked.ap_') as linked:
        for name in linked.namelist():
            apk.writestr(name,linked.read(name),compress_type=zipfile.ZIP_STORED if name.endswith('.arsc') else zipfile.ZIP_DEFLATED)
    for entry in res.infolist():
        if entry.filename.endswith('.dex'): raise ValueError('stale DEX')
        apk.writestr(entry.filename,res.read(entry),compress_type=zipfile.ZIP_STORED if entry.filename.endswith(('.so','.arsc')) else zipfile.ZIP_DEFLATED)
    for dex in sorted(Path('dex').glob('*.dex')):
        apk.write(dex,dex.name,zipfile.ZIP_DEFLATED)
run(tools/'zipalign','-P','16','-f','4','package.apk','unsigned.apk')
run(tools/'aapt','dump','badging','unsigned.apk')
data=Path('unsigned.apk').read_bytes()
s3=boto3.client('s3')
key=os.environ['OUTPUT_PREFIX']+'/'+os.environ['CODEBUILD_BUILD_ID'].split(':')[-1]+'/'
bucket=os.environ['RELEASE_BUCKET']
def upload(name,content):
    s3.put_object(Bucket=bucket,Key=key+name,Body=content)
upload('unsigned.apk',data)
# Text chunks allow retrieval over the workspace's text-only AWS connection.
enc=base64.b64encode(lzma.compress(data,preset=3))
parts=[enc[i:i+80000] for i in range(0,len(enc),80000)]
with concurrent.futures.ThreadPoolExecutor(8) as pool:
    list(pool.map(lambda i:upload('part-%03d'%i,parts[i]),range(len(parts))))
report=dict(sha256=hashlib.sha256(data).hexdigest(),parts=len(parts),size=len(data))
upload('manifest.json',json.dumps(report).encode())
print('Unsigned Android artifact',report)
