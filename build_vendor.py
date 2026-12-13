#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
组装 H7000 vendor 分区目录树 (staging)

输入:
  vendor_src/        <- proprietary_vendor_eebbk_H7000 (lineage-20-testing)
  device_src/        <- android_device_eebbk_H7000 (lineage-20-testing)
  selinux_labels.json <- 从真实编译 vendor.img 提取的 路径->标签 映射(必要修正)
输出:
  staging/      <- vendor 分区内容
  fs_config     <- mkfs 用的权限表
"""
import os, re, sys, shutil, subprocess
from collections import Counter

VENDOR_SRC = 'vendor_src'
DEVICE_SRC = 'device_src'
STAGING = 'staging'

LOG = open('build.log', 'w', encoding='utf8')
def P(*a):
    s = ' '.join(str(x) for x in a)
    print(s, flush=True)
    LOG.write(s + '\n'); LOG.flush()


# ---------------------------------------------------------------- 1. vendor.mk
def parse_vendor_mk(path):
    """解析 PRODUCT_COPY_FILES 的 src:dst 映射

    vendor.mk 形如:
        PRODUCT_COPY_FILES += \\
            vendor/EEBBK/H7000/proprietary/a.so:$(TARGET_COPY_OUT_VENDOR)/lib/a.so \\
            vendor/EEBBK/H7000/proprietary/b.so:$(TARGET_COPY_OUT_VENDOR)/lib/b.so

    做法: 先把续行符去掉得到完整的逻辑行, 再用正则找所有
    `<src>:<dst>` 对 (src 含 proprietary/, dst 含 TARGET_COPY_OUT_)。
    """
    text = open(path, encoding='utf8', errors='replace').read()
    # 去掉续行符: 反斜杠 + 换行 -> 空格
    text = text.replace('\\\n', ' ')
    text = text.replace('\\\r\n', ' ')

    out = []
    # 匹配: (含 proprietary/ 的路径) : (含 $(TARGET_COPY_OUT_ 的路径)
    pat = re.compile(
        r'([A-Za-z0-9_\-./]*proprietary/[^\s:]+)'      # src
        r'\s*:\s*'
        r'(\$\(TARGET_COPY_OUT_[A-Z_]+\)[^\s\\]+)')     # dst
    for m in pat.finditer(text):
        src, dst = m.group(1), m.group(2)
        dst = (dst.replace('$(TARGET_COPY_OUT_VENDOR)', 'vendor')
                  .replace('$(TARGET_COPY_OUT_SYSTEM_EXT)', 'system_ext')
                  .replace('$(TARGET_COPY_OUT_SYSTEM)', 'system')
                  .replace('$(TARGET_COPY_OUT_PRODUCT)', 'product')
                  .replace('$(TARGET_COPY_OUT_ODM)', 'odm'))
        if dst.startswith('vendor/'):
            dst = dst[len('vendor/'):]
        else:
            continue                        # system_ext 等不进 vendor 分区
        sm = re.search(r'proprietary/(.+)$', src)
        if not sm:
            continue
        out.append((sm.group(1), dst))
    return out


# ---------------------------------------------------------------- 2. config.fs
def parse_config_fs(path):
    rules, aids, cur = {}, {}, None
    for line in open(path, encoding='utf8', errors='replace'):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        sec = re.match(r'^\[(.+)\]$', line)
        if sec:
            cur = sec.group(1)
            if cur.startswith('AID_'):
                aids[cur] = None
            else:
                rules[cur] = {}
            continue
        if ':' not in line or cur is None:
            continue
        k, v = [x.strip() for x in line.split(':', 1)]
        if cur.startswith('AID_'):
            if k == 'value':
                aids[cur] = int(v)
        else:
            rules[cur][k] = v
    return rules, aids


AID = {
    'AID_ROOT': 0, 'AID_SYSTEM': 1000, 'AID_RADIO': 1001, 'AID_BLUETOOTH': 1002,
    'AID_GRAPHICS': 1003, 'AID_INPUT': 1004, 'AID_AUDIO': 1005, 'AID_CAMERA': 1006,
    'AID_LOG': 1007, 'AID_COMPASS': 1008, 'AID_MOUNT': 1009, 'AID_WIFI': 1010,
    'AID_ADB': 1011, 'AID_INSTALL': 1012, 'AID_MEDIA': 1013, 'AID_DRM': 1014,
    'AID_MDNS': 1015, 'AID_GPS': 1021, 'AID_MEDIA_RW': 1023, 'AID_MTP': 1024,
    'AID_NFC': 1027, 'AID_SDCARD_R': 1028, 'AID_CLAT': 1029,
    'AID_MEDIA_DRM': 1031, 'AID_PACKAGE_INFO': 1032, 'AID_LOGD': 1036,
    'AID_SHARED_RELRO': 1037, 'AID_DBUS': 1038, 'AID_MEDIA_EX': 1040,
    'AID_AUDIOSERVER': 1041, 'AID_METRICSD': 1043, 'AID_WEBSERV': 1044,
    'AID_DEBUGGERD': 1045, 'AID_MEDIA_CODEC': 1046, 'AID_CAMERASERVER': 1047,
    'AID_FIREWALL': 1048, 'AID_TRUNKS': 1049, 'AID_NVRAM': 1050,
    'AID_SECURE_ELEMENT': 1051, 'AID_LMKD': 1052, 'AID_RFS': 1054,
    'AID_SHELL': 2000, 'AID_CACHE': 2001, 'AID_DIAG': 2002,
    'AID_NET_BW_ADMIN': 3001, 'AID_NET_BW_ACCT': 3002, 'AID_NET_BT_STACK': 3003,
    'AID_INET': 3004, 'AID_NET_RAW': 3005, 'AID_NET_ADMIN': 3006,
    'AID_NET_BW_STATS': 3007, 'AID_EVERYBODY': 9997, 'AID_MISC': 9998,
    'AID_NOBODY': 9999,
}

def aid_to_uid(name, extra):
    if name is None:
        return 0
    if name in AID:
        return AID[name]
    if name in extra and extra[name] is not None:
        return extra[name]
    try:
        return int(name)
    except (TypeError, ValueError):
        return 0


CAP = {
    'CHOWN': 0, 'DAC_OVERRIDE': 1, 'DAC_READ_SEARCH': 2, 'FOWNER': 3, 'FSETID': 4,
    'KILL': 5, 'SETGID': 6, 'SETUID': 7, 'SETPCAP': 8, 'LINUX_IMMUTABLE': 9,
    'NET_BIND_SERVICE': 10, 'NET_BROADCAST': 11, 'NET_ADMIN': 12, 'NET_RAW': 13,
    'IPC_LOCK': 14, 'IPC_OWNER': 15, 'SYS_MODULE': 16, 'SYS_RAWIO': 17,
    'SYS_CHROOT': 18, 'SYS_PTRACE': 19, 'SYS_PACCT': 20, 'SYS_ADMIN': 21,
    'SYS_BOOT': 22, 'SYS_NICE': 23, 'SYS_RESOURCE': 24, 'SYS_TIME': 25,
    'SYS_TTY_CONFIG': 26, 'MKNOD': 27, 'LEASE': 28, 'AUDIT_WRITE': 29,
    'AUDIT_CONTROL': 30, 'SETFCAP': 31, 'MAC_OVERRIDE': 32, 'MAC_ADMIN': 33,
    'SYSLOG': 34, 'WAKE_ALARM': 35, 'BLOCK_SUSPEND': 36, 'AUDIT_READ': 37,
}

def caps_to_mask(s):
    if not s:
        return 0
    m = 0
    for tok in s.split():
        bit = CAP.get(tok)
        if bit is None:
            bit = CAP.get(tok.replace('CAP_', ''))
        if bit is None:
            try:
                bit = int(tok)
            except ValueError:
                continue
        m |= (1 << bit)
    return m


# ---------------------------------------------------------------- 3. SELinux
SELINUX_RULES = []       # [(regex, label)]
LABEL_MAP = {}           # 路径 -> 标签 (来自真实编译镜像)
SELINUX_WARNED = False
DEFAULT_LABEL = 'u:object_r:vendor_file:s0'


def _fc_to_regex(pattern):
    """file_contexts 的 glob -> python 正则"""
    out, i = [], 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == '*':
            if i + 1 < len(pattern) and pattern[i + 1] == '*':
                out.append('.*'); i += 2
                continue
            out.append('[^/]*'); i += 1
            continue
        if ch == '?':
            out.append('[^/]'); i += 1
            continue
        if ch == '.':
            out.append(r'\.'); i += 1
            continue
        out.append(re.escape(ch)); i += 1
    return '^' + ''.join(out) + '$'


def load_selinux_rules():
    """从 device tree 的 sepolicy/vendor/file_contexts 读规则"""
    rules = []
    fc = os.path.join(DEVICE_SRC, 'sepolicy', 'vendor', 'file_contexts')
    if not os.path.isfile(fc):
        return rules
    for line in open(fc, encoding='utf8', errors='replace'):
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        parts = s.split()
        if len(parts) < 2:
            continue
        pat, label = parts[0], parts[1]
        # file_contexts 里的路径以 / 开头, 相对分区根
        rel = pat[1:] if pat.startswith('/') else pat
        # 去掉尾部的 (/.*)? 之类
        try:
            rules.append((re.compile(_fc_to_regex(rel)), label))
        except re.error:
            continue
    return rules


def load_label_map():
    """selinux_labels.json: 从真实编译的 vendor.img 提取的 路径 -> 标签 映射。

    只收录非 vendor_file 的条目(必要修正), 覆盖:
      - *_exec               bin/ 下需要 domain 转换的可执行文件
      - same_process_hal_file  HAL 库
      - vendor_configs_file    /etc 配置
    """
    p = 'selinux_labels.json'
    if not os.path.isfile(p):
        return {}
    try:
        import json
        data = json.load(open(p, encoding='utf8'))
        # 归一化: JSON 里是 "/bin/xxx", 匹配时用 "bin/xxx"
        out = {}
        for k, v in data.items():
            k2 = k[1:] if k.startswith('/') else k
            out[k2] = v
        return out
    except Exception as ex:
        print(f'    !! 读取 {p} 失败: {ex}')
        return {}


def selinux_label_for(rel):
    """标签解析优先级:
       1. selinux_labels.json 精确匹配 (来自真实编译镜像, 最可信)
       2. device tree file_contexts 规则
       3. 默认 vendor_file
    """
    if rel in LABEL_MAP:
        return LABEL_MAP[rel]
    for rx, label in SELINUX_RULES:
        if rx.match(rel):
            return label
    return DEFAULT_LABEL


# ---------------------------------------------------------------- main
def main():
    if os.path.exists(STAGING):
        shutil.rmtree(STAGING)
    os.makedirs(STAGING)

    P('[1] 解析 vendor.mk')
    mk = os.path.join(VENDOR_SRC, 'H7000-vendor.mk')
    mappings = parse_vendor_mk(mk)
    P(f'    vendor 分区映射: {len(mappings)} 条')
    if not mappings:
        P('    !! 解析失败, 打印文件前 30 行:')
        for i, l in enumerate(open(mk, encoding='utf8', errors='replace').read().splitlines()[:30], 1):
            P(f'      {i:4} {l[:140]}')
        LOG.close()
        sys.exit(1)
    P('    前 5 条:')
    for s, d in mappings[:5]:
        P(f'      {s[:60]:60} -> {d[:60]}')

    P('[2] 解析 config.fs')
    rules, extra_aids = parse_config_fs(os.path.join(DEVICE_SRC, 'config.fs'))
    P(f'    规则 {len(rules)} 条, 额外 AID {len(extra_aids)} 个')
    for k, v in extra_aids.items():
        P(f'      {k} = {v}')

    P('[3] 复制文件')
    copied, missing = 0, []
    for src_rel, dst_rel in mappings:
        src = os.path.join(VENDOR_SRC, 'proprietary', src_rel)
        if not os.path.isfile(src):
            missing.append(src_rel)
            continue
        dst = os.path.join(STAGING, dst_rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        copied += 1
    P(f'    成功 {copied} 个')
    if missing:
        P(f'    缺失 {len(missing)} 个 (前 20):')
        for m in missing[:20]:
            P(f'      {m}')

    P('[4] 创建挂载点空目录')
    for mp in ['bt_firmware', 'dsp', 'firmware_mnt', 'odm', 'rfs', 'lib/modules']:
        os.makedirs(os.path.join(STAGING, mp), exist_ok=True)
        P(f'    /vendor/{mp}')

    P('[5] 复制 ueventd.rc')
    ue = os.path.join(DEVICE_SRC, 'init', 'ueventd.qcom.rc')
    if os.path.isfile(ue):
        shutil.copy2(ue, os.path.join(STAGING, 'ueventd.rc'))
        P('    ok')
    else:
        P(f'    !! 未找到 {ue}')

    P('[6] 生成 build.prop')
    open(os.path.join(STAGING, 'build.prop'), 'w').write(
        '# hand-assembled vendor build.prop\n'
        'ro.product.first_api_level=28\n'
        'ro.vendor.build.security_patch=2018-08-05\n'
        'ro.vendor.product.cpu.abilist=arm64-v8a,armeabi-v7a,armeabi\n'
        'ro.vendor.product.cpu.abilist32=armeabi-v7a,armeabi\n'
        'ro.vendor.product.cpu.abilist64=arm64-v8a\n'
        'ro.product.board=sdm660\n'
        'ro.board.platform=sdm660\n'
        'ro.sf.lcd_density=320\n'
        'ro.product.vendor.brand=EEBBK\n'
        'ro.product.vendor.device=H7000\n'
        'ro.product.vendor.manufacturer=EEBBK\n'
        'ro.product.vendor.model=S5\n'
        'ro.product.vendor.name=lineage_H7000\n'
        '# blobs are from an Android 9 baseline (PRODUCT_SHIPPING_API_LEVEL=28),\n'
        '# do not claim a newer Android version than the blobs actually are\n'
        'ro.vendor.build.version.release=9\n'
        'ro.vendor.build.version.sdk=28\n'
        'ro.vendor.build.type=userdebug\n'
        'ro.vendor.build.tags=test-keys\n')

    P('[7] 加载 SELinux 规则')
    global SELINUX_RULES, LABEL_MAP
    SELINUX_RULES = load_selinux_rules()
    P(f'    file_contexts 规则 {len(SELINUX_RULES)} 条')
    LABEL_MAP = load_label_map()
    P(f'    精确标签映射 {len(LABEL_MAP)} 条 (来自真实编译镜像)')
    if LABEL_MAP:
        from collections import Counter
        c = Counter(LABEL_MAP.values())
        P('    映射标签种类:')
        for lbl, n in c.most_common():
            P(f'      {n:4}  {lbl}')

    P('[8] 应用权限/SELinux 并生成 fs_config')
    fsc = []
    label_stats = Counter()
    for root, dirs, files in os.walk(STAGING):
        for name in dirs + files:
            p = os.path.join(root, name)
            rel = os.path.relpath(p, STAGING).replace('\\', '/')
            is_dir = os.path.isdir(p)
            mode, uid, gid, caps = (0o755 if is_dir else 0o644), 0, 0, 0
            probe, hit = rel, None
            while probe:
                if probe in rules:
                    hit = rules[probe]; break
                if '/' not in probe:
                    break
                probe = probe.rsplit('/', 1)[0]
            if hit:
                if 'mode' in hit:
                    mode = int(hit['mode'], 8)
                uid = aid_to_uid(hit.get('user'), extra_aids)
                gid = aid_to_uid(hit.get('group'), extra_aids)
                caps = caps_to_mask(hit.get('caps'))
            elif rel.startswith('bin/'):
                mode = 0o755
            os.chmod(p, mode)
            try:
                os.chown(p, uid, gid)
            except OSError as ex:
                P(f'    !! chown 失败 {rel}: {ex}')
            # SELinux 标签
            label = selinux_label_for(rel)
            if label:
                try:
                    os.setxattr(p, 'security.selinux', label.encode() + b'\x00')
                    label_stats[label] += 1
                except OSError as ex:
                    if not SELINUX_WARNED:
                        P(f'    !! setxattr 失败(示例 {rel}): {ex}')
                        globals()['SELINUX_WARNED'] = True
            fsc.append((rel, mode, uid, gid, caps))
    with open('fs_config', 'w') as f:
        for rel, mode, uid, gid, caps in sorted(fsc):
            f.write(f'{rel} {mode:o} {uid} {gid} {caps:x}\n')
    P(f'    条目 {len(fsc)}')
    P(f'    实际写入标签 {sum(label_stats.values())} 个, {len(label_stats)} 种:')
    for lbl, n in label_stats.most_common():
        P(f'      {n:5}  {lbl}')

    P('[9] 生成 file_contexts')
    fc = os.path.join(DEVICE_SRC, 'sepolicy', 'vendor', 'file_contexts')
    lines = []
    if os.path.isfile(fc):
        for l in open(fc, encoding='utf8', errors='replace'):
            s = l.strip()
            if s and not s.startswith('#'):
                lines.append(s)
    lines.append('/.* u:object_r:vendor_file:s0')
    open('file_contexts', 'w').write('\n'.join(lines) + '\n')
    P(f'    规则 {len(lines)} 条')

    P('[10] 统计')
    n = sz = 0
    for root, dirs, files in os.walk(STAGING):
        for name in files:
            sz += os.path.getsize(os.path.join(root, name)); n += 1
    P(f'    文件 {n} 个, {sz/1024/1024:.1f} MB')

    LOG.close()
    print('STAGING DONE')


if __name__ == '__main__':
    main()
