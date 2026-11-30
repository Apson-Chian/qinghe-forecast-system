"""从干净的已提交版本生成交付包，并校验文件摘要及Git历史恢复。"""
import argparse
import hashlib
import io
import json
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parents[1]
TITLE = '青河洪水预报系统_二期提交版'
MANIFEST = '文件校验.json'
EVIDENCE_TYPES = {'.json', '.txt', '.csv', '.xml', '.png', '.jpg', '.jpeg'}
SECRET = re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[0-9A-Z]{16}')


def git(repo, *args):
    result = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, check=True)
    return result.stdout


def safe_path(value):
    path = PurePosixPath(value)
    if not value or path.is_absolute() or '..' in path.parts or '\\' in value or ':' in value:
        raise ValueError(f'不安全的包内路径：{value}')
    return path


def check_source_path(value):
    path = safe_path(value)
    blocked = {'.git', '.venv', '__pycache__', 'venv', 'node_modules', '.idea', '.vscode', 'backups', 'reports', 'dist', 'build', 'artifacts', 'releases'}
    if any(part in blocked or part.startswith('.') and part != '.github' for part in path.parts[:-1]):
        raise ValueError(f'源码中含本机或生成目录：{value}')
    name = path.name.lower()
    if (name.startswith('.env') and name != '.env.example' or
            name in {'.netrc', '.npmrc', 'id_rsa', 'id_ed25519'} or
            name.endswith(('.pem', '.key', '.p12', '.pfx', '.db', '.sqlite', '.sqlite3', '.log', '.zip', '.bundle', '.pyc')) or
            '.db-' in name or '.sqlite-' in name or '.sqlite3-' in name):
        raise ValueError(f'源码中含敏感文件或运行产物：{value}')
    if path.parts[:2] == ('data', 'runtime') or path.parts[0] == 'evidence' and value != 'evidence/README.md':
        raise ValueError(f'源码中含运行产物：{value}')


def check_bytes(data, name):
    if SECRET.search(data):
        raise ValueError(f'文件疑似含认证信息，请人工检查：{name}')


def check_zip(z):
    if sum(info.file_size for info in z.infolist()) > 512 * 1024 * 1024:
        raise ValueError('压缩包展开体积超过512MB')
    for info in z.infolist():
        safe_path(info.filename)
        if stat.S_ISLNK(info.external_attr >> 16):
            raise ValueError(f'压缩包不允许符号链接：{info.filename}')


def verify_tree(root):
    metadata = json.loads((root / MANIFEST).read_text(encoding='utf-8'))
    if not isinstance(metadata, dict) or not all(key in metadata for key in ['files', 'commit', 'branch', 'tags']):
        raise ValueError('交付校验文件结构不完整')
    expected = metadata['files']
    if not isinstance(expected, dict) or not isinstance(metadata['branch'], str) or not isinstance(metadata['tags'], list):
        raise ValueError('交付校验文件字段类型不正确')
    for rel, digest in expected.items():
        if not isinstance(rel, str) or not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError('交付校验文件中的摘要格式不正确')
    actual = {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file() and p != root / MANIFEST}
    if actual != set(expected):
        raise ValueError('交付文件清单与实际内容不一致')
    for rel, digest in expected.items():
        safe_path(rel)
        path = root / rel
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f'文件摘要不一致：{rel}')
    with tempfile.TemporaryDirectory(prefix='qinghe-restore-') as tmp:
        restored = Path(tmp) / 'restored'
        subprocess.run(['git', 'clone', '--quiet', '--no-checkout', '--branch', metadata['branch'],
                        str(root / 'Git历史.bundle'), str(restored)], check=True, capture_output=True)
        git(restored, 'bundle', 'verify', str(root / 'Git历史.bundle'))
        if git(restored, 'rev-parse', 'HEAD').decode().strip() != metadata['commit']:
            raise ValueError('恢复的Git提交与源码版本不一致')
        if set(git(restored, 'tag', '--list').decode().splitlines()) != set(metadata['tags']):
            raise ValueError('恢复的Git标签与发布记录不一致')
        # 同时核对源码与对应Git对象，避免仅修改摘要文件掩盖源码漂移。
        for rel in expected:
            if rel.startswith('qinghe-forecast-system/'):
                source_rel = rel.removeprefix('qinghe-forecast-system/')
                check_source_path(source_rel)
                if git(restored, 'show', f"{metadata['commit']}:{source_rel}") != (root / rel).read_bytes():
                    raise ValueError(f'源码与Git记录不一致：{source_rel}')
    return metadata


def verify_package(archive):
    with tempfile.TemporaryDirectory(prefix='qinghe-package-check-') as tmp:
        folder = Path(tmp)
        with zipfile.ZipFile(archive) as z:
            check_zip(z)
            roots = {PurePosixPath(n).parts[0] for n in z.namelist()}
            if len(roots) != 1:
                raise ValueError('交付包必须只有一个顶层目录')
            z.extractall(folder)
        return verify_tree(folder / roots.pop())


def build_package(repo, output, report=None, evidence_dir=None):
    repo = Path(repo).resolve()
    output = Path(output).resolve()
    if Path(git(repo, 'rev-parse', '--show-toplevel').decode().strip()).resolve() != repo:
        raise ValueError('请从项目根目录打包')
    if git(repo, 'status', '--porcelain', '--untracked-files=normal').strip():
        raise ValueError('工作区有未提交修改，请先检查并提交后再打包')
    if output.is_relative_to(repo):
        raise ValueError('输出目录必须位于源码仓库之外')
    if output.exists():
        raise FileExistsError(f'输出目录已存在，请选择新目录：{output}')
    head = git(repo, 'rev-parse', 'HEAD').decode().strip()
    branch = git(repo, 'symbolic-ref', '--short', 'HEAD').decode().strip()
    tags = git(repo, 'tag', '--list').decode().splitlines()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.qinghe-release-', dir=output.parent) as tmp:
        work = Path(tmp)
        release = work / TITLE
        release.mkdir()
        data = git(repo, 'archive', '--format=zip', '--prefix=qinghe-forecast-system/', 'HEAD')
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            check_zip(z)
            for info in z.infolist():
                if info.is_dir():
                    continue
                rel = info.filename.removeprefix('qinghe-forecast-system/')
                check_source_path(rel)
                check_bytes(z.read(info), rel)
            z.extractall(release)
        git(repo, 'bundle', 'create', str(release / 'Git历史.bundle'), '--all')
        if report is not None:
            report = Path(report)
            if report.is_symlink() or report.suffix.lower() != '.docx' or not report.is_file():
                raise ValueError('报告必须是普通DOCX文件')
            with zipfile.ZipFile(report) as z:
                if 'word/document.xml' not in z.namelist():
                    raise ValueError('报告不是有效的Word文档')
            shutil.copy2(report, release / '二期总结报告.docx')
        if evidence_dir is not None:
            evidence_dir = Path(evidence_dir)
            if evidence_dir.is_symlink() or not evidence_dir.is_dir():
                raise ValueError('验收材料必须是普通目录')
            for path in sorted(evidence_dir.rglob('*')):
                if path.is_symlink():
                    raise ValueError(f'验收材料不允许符号链接：{path.name}')
                if not path.is_file():
                    continue
                rel = path.relative_to(evidence_dir)
                safe_path(rel.as_posix())
                if path.suffix.lower() not in EVIDENCE_TYPES or path.name.startswith('.'):
                    raise ValueError(f'验收材料类型不允许：{rel}')
                check_bytes(path.read_bytes(), rel.as_posix())
                target = release / '验收材料' / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
        (release / '提交说明.txt').write_text(
            f'青河流域洪水预报系统二期提交版\n\n源码提交：{head}\n分支：{branch}\n标签：{", ".join(tags) or "无"}\n'
            '先阅读源码目录中的README.md，按说明启动和检查。\n'
            'Git历史.bundle包含完整提交记录，可用 git clone Git历史.bundle restored-system 恢复。\n'
            'Word报告和验收材料独立放置；源码不含本机环境、运行数据库及生成物。\n'
            '核验本包：python qinghe-forecast-system/scripts/package_submission.py --verify 本压缩包路径\n', encoding='utf-8')
        metadata = {'commit': head, 'branch': branch, 'tags': tags,
                    'created_at': datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
                    'files': {p.relative_to(release).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                              for p in sorted(release.rglob('*')) if p.is_file()}}
        (release / MANIFEST).write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        verify_tree(release)
        archive = work / (TITLE + '.zip')
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for path in sorted(release.rglob('*')):
                if path.is_file():
                    z.write(path, TITLE + '/' + path.relative_to(release).as_posix())
        verify_package(archive)
        # 校验期间若有新提交或工作区变化，整次打包作废。
        if git(repo, 'rev-parse', 'HEAD').decode().strip() != head or git(repo, 'status', '--porcelain').strip():
            raise ValueError('打包期间仓库发生变化，请重新打包')
        output.mkdir()
        shutil.copy2(archive, output / archive.name)
        summary = {'commit': head, 'tags': tags, 'file_count': len(metadata['files']),
                   'archive': archive.name, 'sha256': hashlib.sha256(archive.read_bytes()).hexdigest(), 'verified': True}
        (output / '交付校验.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        return output / archive.name


def main():
    parser = argparse.ArgumentParser(description='生成或检查二期作业交付包')
    parser.add_argument('--output', type=Path, help='仓库外的新输出目录')
    parser.add_argument('--report', type=Path, help='已完成排版检查的Word报告')
    parser.add_argument('--evidence-dir', type=Path, help='整理后的验收材料目录')
    parser.add_argument('--verify', type=Path, help='检查已有交付压缩包')
    args = parser.parse_args()
    try:
        if args.verify:
            metadata = verify_package(args.verify)
            print(f"交付包校验通过，源码提交：{metadata['commit']}")
        else:
            output = args.output or REPO.parent / ('二期最终提交_' + datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d'))
            print('交付包已生成并校验：' + str(build_package(REPO, output, args.report, args.evidence_dir)))
    except (ValueError, OSError, subprocess.CalledProcessError, zipfile.BadZipFile) as error:
        parser.exit(1, f'打包失败：{error}\n')


if __name__ == '__main__':
    main()
