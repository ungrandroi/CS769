"""Record source identity without copying a runner or its dependencies."""
from pathlib import Path
import hashlib,json,subprocess
from importlib.metadata import version, PackageNotFoundError

def package_hashes():
    from cs769.runtime.paths import package_root, source_root, config_catalog
    project=source_root()
    directories=([(name, project/name) for name in ("base","datasets","models","tasks")]
                 if project else [("cs769", package_root())])
    out={"conf/config.json":hashlib.sha256(config_catalog().read_bytes()).hexdigest()}
    for prefix, directory in directories:
        for p in sorted(directory.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and p.suffix in (".py",".json") and "docs" not in p.relative_to(directory).parts:
                out[prefix+"/"+p.relative_to(directory).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
    return out

def source_identity():
    from cs769.runtime.paths import source_root, workspace_root
    source = source_root()
    workspace = workspace_root()
    def git(root, *args):
        if root is None:
            return None
        r=subprocess.run(["git","-C",str(root),*args],text=True,capture_output=True)
        return r.stdout.strip() if r.returncode==0 else None
    deps={}
    for name in ("openai","tiktoken","tokenizers","setuptools"):
        try:deps[name]=version(name)
        except PackageNotFoundError:deps[name]=None
    vendor=git(workspace, "ls-files", "--stage", "--", "third_party/gorilla")
    pin=vendor.split()[1] if vendor and vendor.startswith("160000 ") else None
    return {"git_commit":git(source, "rev-parse","HEAD"),"git_branch":git(source, "branch","--show-current"),
            "package_sha256":package_hashes(),"dependencies":deps,"bfcl_vendor_commit":pin}
