import requests
import json
import subprocess
import os
import sys
import argparse
import hashlib

# 定义目标文件路径
MANIFEST_PATH = "patches/manifest.json"

def get_local_manifest():
    """读取本地 manifest.json"""
    try:
        with open(MANIFEST_PATH, "r") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}

def check_upstream_updates(only_mode="all"):
    """检查上游是否有更新"""
    manifest = get_local_manifest()
    
    needs_update = False

    # 1. 检查 GitLab SUSFS
    if only_mode in ["all", "susfs"]:
        try:
            headers = {}
            if os.environ.get("GITLAB_TOKEN"):
                headers["PRIVATE-TOKEN"] = os.environ.get("GITLAB_TOKEN")
                
            r = requests.get(
                "https://gitlab.com/api/v4/projects/simonpunk%2Fsusfs4ksu/repository/commits?per_page=1", 
                headers=headers
            )
            r.raise_for_status()
            latest_susfs_commit = r.json()[0]["id"]
            if manifest.get("susfs_commit") != latest_susfs_commit:
                print(f"SUSFS updated: {manifest.get('susfs_commit')} -> {latest_susfs_commit}")
                needs_update = True
        except Exception as e:
            print(f"Error checking SUSFS: {e}")
            needs_update = True # 出错了默认去拉取，防止漏更

    # 2. 检查 NoMount
    if only_mode in ["all", "nomount"]:
        try:
            headers = {}
            if os.environ.get("GITHUB_TOKEN"):
                headers["Authorization"] = f"token {os.environ.get('GITHUB_TOKEN')}"
                
            r = requests.get(
                "https://api.github.com/repos/maxsteeel/nomount/releases/latest",
                headers=headers
            )
            r.raise_for_status()
            latest_nomount_tag = r.json()["tag_name"]
            if manifest.get("nomount_tag") != latest_nomount_tag:
                print(f"NoMount updated: {manifest.get('nomount_tag')} -> {latest_nomount_tag}")
                needs_update = True
        except Exception as e:
            print(f"Error checking NoMount: {e}")
            needs_update = True

    if not needs_update:
        print("No updates found upstream. Exiting early.")
        return False
        
    return True

def download_susfs(latest_susfs_commit):
    """下载并更新 SUSFS 补丁"""
    print(f"Downloading SUSFS patches (commit: {latest_susfs_commit})...")
    # TODO: 在这里实现真正的下载逻辑（例如使用 git clone 或者直接下载 patch）
    # 示例：subprocess.run(["git", "clone", "https://gitlab.com/simonpunk/susfs4ksu.git", "temp_susfs"])
    pass

def download_nomount(latest_nomount_tag):
    """下载并更新 NoMount 补丁"""
    print(f"Downloading NoMount patches (tag: {latest_nomount_tag})...")
    # TODO: 在这里实现真正的下载逻辑
    pass

def update_manifest(only_mode="all"):
    """更新 manifest.json 中的 commit 和 tag 信息"""
    manifest = get_local_manifest()
    
    # 重新获取最新版本号用于记录
    if only_mode in ["all", "susfs"]:
        headers = {"PRIVATE-TOKEN": os.environ.get("GITLAB_TOKEN")} if os.environ.get("GITLAB_TOKEN") else {}
        r = requests.get("https://gitlab.com/api/v4/projects/simonpunk%2Fsusfs4ksu/repository/commits?per_page=1", headers=headers)
        manifest["susfs_commit"] = r.json()[0]["id"]
        
    if only_mode in ["all", "nomount"]:
        headers = {"Authorization": f"token {os.environ.get('GITHUB_TOKEN')}"} if os.environ.get("GITHUB_TOKEN") else {}
        r = requests.get("https://api.github.com/repos/maxsteeel/nomount/releases/latest", headers=headers)
        manifest["nomount_tag"] = r.json()["tag_name"]

    # 确保目录存在
    os.makedirs(os.path.dirname(MANIFEST_PATH), exist_ok=True)
    
    with open(MANIFEST_PATH, "w") as f:
        json.dump(manifest, f, indent=2)
    print("manifest.json updated.")

def main():
    parser = argparse.ArgumentParser(description="Sync upstream patches")
    parser.add_argument("--update", action="store_true", help="Update upstream patches")
    parser.add_argument("--only", type=str, default="all", choices=["all", "susfs", "nomount"], help="What to refresh")
    args = parser.parse_args()

    if not args.update:
        print("Only --update mode is supported for now.")
        sys.exit(1)

    # 1. 检查上游是否有更新
    if not check_upstream_updates(args.only):
        sys.exit(0) # 不需要更新，直接退出，YAML 中的 git status 会检测到没有变化

    # 2. 执行下载 (这里需要补充你实际的下载逻辑)
    # 为了演示，我们假设下载函数已经存在
    if args.only in ["all", "susfs"]:
        # 获取最新的 commit 传给下载函数
        headers = {"PRIVATE-TOKEN": os.environ.get("GITLAB_TOKEN")} if os.environ.get("GITLAB_TOKEN") else {}
        r = requests.get("https://gitlab.com/api/v4/projects/simonpunk%2Fsusfs4ksu/repository/commits?per_page=1", headers=headers)
        download_susfs(r.json()[0]["id"])
        
    if args.only in ["all", "nomount"]:
        headers = {"Authorization": f"token {os.environ.get('GITHUB_TOKEN')}"} if os.environ.get("GITHUB_TOKEN") else {}
        r = requests.get("https://api.github.com/repos/maxsteeel/nomount/releases/latest", headers=headers)
        download_nomount(r.json()["tag_name"])

    # 3. 更新 manifest.json
    update_manifest(args.only)

if __name__ == "__main__":
    main()
