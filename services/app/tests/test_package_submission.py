"""发布打包回归：干净版本、历史恢复、敏感文件和压缩包完整性。"""
import importlib.util
import json
import subprocess
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('package_submission', REPO / 'scripts/package_submission.py')
package = importlib.util.module_from_spec(spec)
spec.loader.exec_module(package)


@pytest.fixture()
def sample_repo(tmp_path):
    repo = tmp_path / 'repo'
    repo.mkdir()
    for args in [('init', '-b', 'main'), ('config', 'user.name', '测试用户'),
                 ('config', 'user.email', 'test@example.invalid')]:
        subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True)
    (repo / 'README.md').write_text('测试项目\n', encoding='utf-8')
    (repo / '.gitignore').write_text('evidence/\nreports/\n', encoding='utf-8')
    subprocess.run(['git', '-C', str(repo), 'add', '.'], check=True)
    subprocess.run(['git', '-C', str(repo), 'commit', '-m', '建立测试样本'], check=True, capture_output=True)
    subprocess.run(['git', '-C', str(repo), 'tag', '验收样本'], check=True)
    return repo


def test_clean_package_restores_source_and_history(sample_repo, tmp_path):
    archive = package.build_package(sample_repo, tmp_path / 'out')
    metadata = package.verify_package(archive)
    assert metadata['tags'] == ['验收样本']
    assert 'qinghe-forecast-system/README.md' in metadata['files']
    assert 'Git历史.bundle' in metadata['files']


@pytest.mark.parametrize('kind', ['tracked', 'untracked'])
def test_dirty_worktree_rejected(sample_repo, tmp_path, kind):
    target = sample_repo / ('README.md' if kind == 'tracked' else 'new.txt')
    target.write_text('尚未提交', encoding='utf-8')
    with pytest.raises(ValueError, match='未提交'):
        package.build_package(sample_repo, tmp_path / 'out')
    assert not (tmp_path / 'out').exists()


def test_tracked_environment_file_rejected(sample_repo, tmp_path):
    (sample_repo / '.env').write_text('PASSWORD=example\n', encoding='utf-8')
    subprocess.run(['git', '-C', str(sample_repo), 'add', '.env'], check=True)
    subprocess.run(['git', '-C', str(sample_repo), 'commit', '-m', '添加测试配置'], check=True, capture_output=True)
    with pytest.raises(ValueError, match='敏感文件'):
        package.build_package(sample_repo, tmp_path / 'out')


def test_evidence_symlink_rejected(sample_repo, tmp_path):
    evidence = sample_repo / 'evidence'
    evidence.mkdir()
    private = tmp_path / 'private.txt'
    private.write_text('private', encoding='utf-8')
    try:
        (evidence / 'linked.txt').symlink_to(private)
    except OSError:
        pytest.skip('当前系统未开放符号链接权限')
    with pytest.raises(ValueError, match='符号链接'):
        package.build_package(sample_repo, tmp_path / 'out', evidence_dir=evidence)


def test_changed_payload_detected(sample_repo, tmp_path):
    archive = package.build_package(sample_repo, tmp_path / 'out')
    modified = tmp_path / 'modified.zip'
    with zipfile.ZipFile(archive) as src, zipfile.ZipFile(modified, 'w') as dst:
        for info in src.infolist():
            data = src.read(info)
            if info.filename.endswith('/README.md'):
                data = b'changed'
            dst.writestr(info, data)
    with pytest.raises(ValueError, match='摘要不一致'):
        package.verify_package(modified)


def test_archive_path_traversal_rejected(tmp_path):
    archive = tmp_path / 'bad.zip'
    with zipfile.ZipFile(archive, 'w') as z:
        z.writestr('../escape.txt', 'bad')
    with pytest.raises(ValueError, match='不安全'):
        package.verify_package(archive)
    assert not (tmp_path / 'escape.txt').exists()
