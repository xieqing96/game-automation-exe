"""
License 签发工具（管理员用）
在每台目标设备上运行一次，生成本机专属的 device.license

用法：
  python license_tool.py

交互式输入账号密码和3个角色，自动采集本机硬件指纹并签发。
"""

from core.device import get_device_id, generate_license


def main():
    print("=" * 50)
    print("  License 签发工具")
    print("=" * 50)

    device_id = get_device_id()
    print(f"\n本机设备ID: {device_id}")
    print("（请记录此ID，用于和设备-账号对应表登记）\n")

    username = input("账号: ").strip()
    password = input("密码: ").strip()

    roles = []
    for i in range(3):
        role = input(f"角色 {i+1}: ").strip()
        roles.append(role)

    generate_license(username, password, roles, device_id=device_id)
    print("\n完成。device.license 已生成在当前目录，请勿修改文件内容。")


if __name__ == "__main__":
    main()
