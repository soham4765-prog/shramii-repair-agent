"""Local runtime for a fresh Ubuntu x86-64 Colab VM. Uses loopback only."""
import hashlib, os, platform, subprocess, tarfile, tempfile, shutil
from pathlib import Path
from urllib.request import urlretrieve

def start():
    import sys, zipfile
    root=Path(tempfile.mkdtemp(prefix='repair-',dir='/tmp'))
    root.chmod(0o755)
    pg=root/'pg'
    pg.mkdir(mode=0o700)
    # Use only the standalone Linux executables, never import a different Python ABI.
    subprocess.run([sys.executable,'-m','pip','download','--only-binary=:all:',
                    '--no-deps','--python-version','312','-d',str(root),'pgserver==0.1.4'],check=True)
    with zipfile.ZipFile(next(root.glob('pgserver*.whl'))) as bundle:
        bundle.extractall(root)
    binpath=root/'pgserver'/'pginstall'/'bin'
    for executable in binpath.iterdir():
        executable.chmod(0o755)
    prefix=[]
    if os.geteuid()==0:
        shutil.chown(pg,user='nobody')
        prefix=['runuser','-u','nobody','--']
    subprocess.run(prefix+[str(binpath/'initdb'),'-U','postgres','-D',str(pg)],check=True,cwd='/tmp')
    subprocess.run(prefix+[str(binpath/'pg_ctl'),'-D',str(pg),'-l',str(pg/'server.log'),
                   '-o',"-k '' -h 127.0.0.1 -p 55432",'start'],check=True,cwd='/tmp')
    os.environ['DATABASE_URL']='postgresql://postgres@127.0.0.1:55432/postgres'
    if platform.machine() != 'x86_64':
        raise RuntimeError('Use the Docker setup on non-x86 hosts.')
    archive=root/'mongo.tgz'
    urlretrieve('https://fastdl.mongodb.org/linux/mongodb-linux-x86_64-ubuntu2204-7.0.14.tgz',archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest()!='b4cf8caae108785135ecc8b86ad8ed6df5d6efb84b9b95a50ecba2fc246ce084':
        raise RuntimeError('MongoDB download checksum mismatch')
    binary=root/'mongod'
    with tarfile.open(archive) as tar:
        entry=next(x for x in tar if x.name.endswith('/bin/mongod') and x.isfile())
        with binary.open('wb') as out:
            shutil.copyfileobj(tar.extractfile(entry),out)
    binary.chmod(0o700)
    data=root/'mongo'
    data.mkdir()
    subprocess.run([str(binary),'--dbpath',str(data),'--logpath',str(root/'mongo.log'),
                    '--bind_ip','127.0.0.1','--nounixsocket','--port','27017','--fork'],check=True)
    os.environ['MONGO_URI']='mongodb://127.0.0.1:27017'
    return pg
