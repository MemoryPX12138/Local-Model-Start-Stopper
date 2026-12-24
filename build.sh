#!/usr/bin/env bash
# build.sh —— pcwake FPK 打包 / 安装脚本（在飞牛本机运行）
#
# 用法：
#   ./build.sh                         # 打包（未签名，本地调试）-> dist/pcwake.fpk
#   ./build.sh --sign                  # 用已导入的 fnpack 开发者证书签名打包（上架用）
#   ./build.sh --sign --key k --cert c # 指定证书文件签名打包
#   ./build.sh --install               # 打包 + 通过 appcenter-cli install-fpk 安装 .fpk
#   ./build.sh --install-fpk           # 不重新打包，直接用已有 dist/pcwake.fpk 安装
#   ./build.sh --clean                 # 清理 build/ 与 dist/
#
# 注意：本应用 run-as=package（包用户运行），fnOS 的 install-local（目录直装）在该模式下会因
# /tmp 临时 payload 权限失败（错误码 10237）。请始终用 .fpk 安装（GUI 手动安装或 install-fpk）。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="${HERE}/src"
BUILD_ROOT="${HERE}/build"
DIST="${HERE}/dist"
FNPACK="${FNPACK:-/usr/trim/bin/fnpack}"
APPCENTER_CLI="${APPCENTER_CLI:-/usr/trim/bin/appcenter-cli}"

APPNAME=""
VERSION=""
DO_INSTALL=0
DO_INSTALL_FPK_ONLY=0
DO_INSTALL_LOCAL=0
AUTOSTART="yes"
VOLUME=1
CLEAN=0
SIGN=0
KEY=""
CERT=""

usage() { sed -n '2,13p' "${BASH_SOURCE[0]}"; }

while [ $# -gt 0 ]; do
    case "$1" in
        --appname) APPNAME="${2:?}"; shift 2 ;;
        --version) VERSION="${2:?}"; shift 2 ;;
        --install) DO_INSTALL=1; shift ;;
        --install-fpk) DO_INSTALL_FPK_ONLY=1; shift ;;
        # 兼容旧调用方式：重定向为打包后 install-fpk（不再使用 install-local 目录直装）
        --install-local) DO_INSTALL_LOCAL=1; shift ;;
        --autostart) AUTOSTART="${2:?}"; shift 2 ;;
        --volume) VOLUME="${2:?}"; shift 2 ;;
        --clean) CLEAN=1; shift ;;
        --sign) SIGN=1; shift ;;
        --key) KEY="${2:?}"; shift 2 ;;
        --cert) CERT="${2:?}"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "未知参数: $1" >&2; usage; exit 2 ;;
    esac
done

if [ "${CLEAN}" = "1" ]; then
    rm -rf "${BUILD_ROOT}" "${DIST}"
    echo "已清理 ${BUILD_ROOT} 与 ${DIST}"
    exit 0
fi

# 清理源码树里可能残留的 Python 字节码缓存
find "${SRC}" -type d -name '__pycache__' -exec rm -rf {} + 2>/dev/null || true
find "${SRC}" -name '*.pyc' -delete 2>/dev/null || true

mkdir -p "${DIST}"

if [ "${DO_INSTALL_FPK_ONLY}" = "1" ] && [ "${DO_INSTALL}" = "0" ] && [ "${DO_INSTALL_LOCAL}" = "0" ]; then
    FPK_OUT="${DIST}/pcwake.fpk"
    [ -f "${FPK_OUT}" ] || { echo "找不到 ${FPK_OUT}，请先运行 ./build.sh 打包" >&2; exit 1; }
    echo "==> appcenter-cli install-fpk ${FPK_OUT} -v ${VOLUME}"
    sudo -n "${APPCENTER_CLI}" install-fpk "${FPK_OUT}" -v "${VOLUME}"
    exit 0
fi

[ -d "${SRC}" ] || { echo "缺少源目录: ${SRC}" >&2; exit 1; }
[ -r "${SRC}/manifest" ] || { echo "缺少 manifest" >&2; exit 1; }

manifest_get() {
    sed -nE "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" "${SRC}/manifest" | head -n 1 | tr -d '\r'
}
[ -n "${APPNAME}" ] || APPNAME="$(manifest_get appname)"
[ -n "${VERSION}" ] || VERSION="$(manifest_get version)"
[ -n "${APPNAME}" ] && [ -n "${VERSION}" ] || { echo "无法确定 appname/version" >&2; exit 1; }

STAGE="${BUILD_ROOT}/${APPNAME}-${VERSION}"
rm -rf "${STAGE}"
mkdir -p "${STAGE}"
cp -a "${SRC}/." "${STAGE}/"

# 清理字节码缓存与开发残留
find "${STAGE}" -type d -name '__pycache__' -exec rm -rf {} + 2>/dev/null || true
find "${STAGE}" -name '*.pyc' -delete 2>/dev/null || true

# 统一权限：目录 755，文件 644，cmd 脚本 755
find "${STAGE}" -type d -exec chmod 755 {} + 2>/dev/null || true
find "${STAGE}" -type f -exec chmod 644 {} + 2>/dev/null || true
chmod 755 "${STAGE}"/cmd/* 2>/dev/null || true
chmod 644 "${STAGE}/manifest" "${STAGE}/config/"* "${STAGE}/app/ui/config" 2>/dev/null || true
chmod -R a+rX "${STAGE}" 2>/dev/null || true

echo "==> 构建目录: ${STAGE}"
[ -x "${FNPACK}" ] || { echo "找不到 fnpack: ${FNPACK}" >&2; exit 1; }

if [ "${SIGN}" = "1" ]; then
    _sign_args=()
    [ -n "${KEY}" ] && _sign_args+=(--key "${KEY}")
    [ -n "${CERT}" ] && _sign_args+=(--cert "${CERT}")
    # 不加 sudo：开发者证书默认保存在当前用户目录，sudo 到 root 后 fnpack 会找不到证书
    ( cd "${STAGE}" && "${FNPACK}" build -d "${STAGE}" "${_sign_args[@]}" )
else
    ( cd "${STAGE}" && "${FNPACK}" build --nosign -d "${STAGE}" )
fi

FPK="$(ls -1 "${STAGE}"/*.fpk 2>/dev/null | head -n 1)"
if [ -z "${FPK}" ]; then
    echo "打包失败：未生成 .fpk" >&2
    exit 1
fi
cp "${FPK}" "${DIST}/pcwake.fpk"
cp "${FPK}" "${DIST}/${APPNAME}-${VERSION}.fpk"
rm -f "${FPK}"
echo "==> 已生成: ${DIST}/pcwake.fpk 及 ${DIST}/${APPNAME}-${VERSION}.fpk"

if [ "${DO_INSTALL}" = "1" ] || [ "${DO_INSTALL_LOCAL}" = "1" ]; then
    echo "==> appcenter-cli install-fpk ${DIST}/pcwake.fpk -v ${VOLUME}"
    sudo -n "${APPCENTER_CLI}" install-fpk "${DIST}/pcwake.fpk" -v "${VOLUME}"
fi
