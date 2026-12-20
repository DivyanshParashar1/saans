"""Prepare CodeBuild inputs from the existing SDK resource pack and locked dependencies."""
from pathlib import Path
import hashlib
import json
import argparse
import zipfile
import shutil
import xml.etree.ElementTree as ET

here=Path(__file__).resolve().parent
app=here.parent/'app'
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('output',type=Path)
parser.add_argument('--recording-demo',action='store_true',
                    help='Stage the separate, recordable Saans Demo release')
args=parser.parse_args()
out=args.output
out.mkdir(exist_ok=True,parents=True)
def sha(data):
    return hashlib.sha256(data).hexdigest()
cache=Path.home()/'.gradle/caches/modules-2/files-2.1'
deps=[]
for p in sorted(cache.glob('*/*/*/*/*')):
    if p.suffix not in ('.jar','.aar'):
        continue
    group,artifact,v=p.parts[-5:-2]
    scope='app'
    if p.suffix=='.aar':
        if v=='1.13.0' or not group.startswith('androidx.'):
            continue
    elif group.startswith('androidx.') and 'databinding' not in group:
        pass
    elif p.name=='builder-8.13.2.jar':
        scope='d8'
    elif p.name in ('kotlin-compiler-embeddable-2.3.21.jar','kotlin-compose-compiler-plugin-embeddable-2.3.21.jar',
                    'kotlin-reflect-1.6.10.jar','kotlin-script-runtime-2.3.21.jar'):
        scope='compiler'
    elif p.name in ('junit-4.13.2.jar','hamcrest-core-1.3.jar'):
        scope='test'
    elif p.name not in ('core-3.5.3.jar','annotations-23.0.0.jar','kotlin-stdlib-2.3.21.jar',
                        'kotlinx-coroutines-android-1.10.2.jar','kotlinx-coroutines-core-jvm-1.10.2.jar',
                        'okhttp-4.12.0.jar','okio-jvm-3.6.0.jar','listenablefuture-1.0.jar','jspecify-1.0.0.jar'):
        continue
    repo='https://dl.google.com/dl/android/maven2/' if group.startswith('androidx.') or scope=='d8' else 'https://repo.maven.apache.org/maven2/'
    name=artifact+'-'+v+p.suffix
    url=repo+group.replace('.','/')+'/'+artifact+'/'+v+'/'+name
    deps.append(dict(name=name,url=url,scope=scope,sha256=sha(p.read_bytes())))
(out/'deps.json').write_text(json.dumps(deps,indent=1))
shutil.copy(here/'build.py',out)
for variant in ('main','test'):
    shutil.copytree(app/'src'/variant/'java',out/variant,dirs_exist_ok=True)
config=next((app/'build/generated/source/buildConfig/debug').rglob('BuildConfig.java')).read_text()
if 'DEMO_CAPTURE = false;' not in config or 'APPLICATION_ID = "org.saans.check";' not in config:
    raise ValueError('Refresh the standard debug build without -PdemoCapture before staging')
if args.recording_demo:
    config=(config.replace('DEMO_CAPTURE = false;', 'DEMO_CAPTURE = true;')
            .replace('APPLICATION_ID = "org.saans.check";','APPLICATION_ID = "org.saans.check.demo";')
            .replace('Boolean.parseBoolean("true")','false').replace('"debug"', '"release"'))
(out/'BuildConfig.java').write_text(config)
# Keep library resource IDs in sync with the AndroidX R classes. CodeBuild
# generates the app R class from current resources, including the launcher.
intermediates = app/'build/intermediates'
def intermediate(kind, filename):
    return next((intermediates/kind/'debug').rglob(filename))

ids = intermediate('stable_resource_ids_file', 'stableIds.txt')
if (app/'build.gradle').stat().st_mtime > ids.stat().st_mtime:
    raise ValueError('Refresh cached library resources after a dependency change')
shutil.copy(ids,out)
with zipfile.ZipFile(intermediate('compile_and_runtime_not_namespaced_r_class_jar','R.jar')) as old, zipfile.ZipFile(out/'R.jar','w',zipfile.ZIP_DEFLATED) as z:
    for name in old.namelist():
        if not name.startswith('org/saans/check/R'):
            z.writestr(name,old.read(name))

# Retain the merged SDK levels, providers and receiver supplied by AndroidX.
ET.register_namespace('android','http://schemas.android.com/apk/res/android')
merged=ET.parse(intermediate('packaged_manifests','AndroidManifest.xml'))
source=ET.parse(app/'src/main/AndroidManifest.xml')
merged.find('application').attrib.update(source.find('application').attrib)
if merged.getroot().get('package') != 'org.saans.check':
    raise ValueError('Expected the standard merged Android manifest')
if args.recording_demo:
    android='{http://schemas.android.com/apk/res/android}'
    application=merged.find('application')
    application.set(android+'debuggable','false')
    application.set(android+'label','Saans Demo')
    # Keep the Kotlin namespace and activity name, isolate package-scoped identifiers.
    for node in merged.iter():
        for attr in (android+'name', android+'authorities'):
            value=node.get(attr)
            if value in ('org.saans.check.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION',
                         'org.saans.check.androidx-startup'):
                node.set(attr,value.replace('org.saans.check.', 'org.saans.check.demo.'))
merged.write(out/'AndroidManifest.xml',encoding='utf-8',xml_declaration=True)
shutil.copytree(app/'src/main/res',out/'res',dirs_exist_ok=True)
with zipfile.ZipFile(out/'values.zip','w',zipfile.ZIP_DEFLATED) as z:
    for f in sorted((intermediates/'merged_res/debug').rglob('values*.flat')):
        z.write(f,f.name)
with zipfile.ZipFile(app/'build/outputs/apk/debug/app-debug.apk') as old, zipfile.ZipFile(out/'resources.zip','w',zipfile.ZIP_DEFLATED) as z:
    for name in old.namelist():
        if name.startswith(('lib/','okhttp3/','kotlin/','META-INF/')) and not name.endswith(('.RSA','.SF','.DSA','MANIFEST.MF')):
            z.writestr(name,old.read(name))
print('Dependency count',len(deps))
