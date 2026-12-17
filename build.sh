#!/usr/bin/env bash
# build.sh —— pcwake FPK 打包 / 安装脚本（在飞牛本机运行）
#
# 用法：
#   ./build.sh                          # 打包（未签名，本地调试）-> dist/pcwake.fpk
#   ./build.sh --sign                   # 用已导入的 fnpack 开发者证书签名打包（上架用）
#   ./build.sh --sign --key k --cert c  # 指定证书文件签名打包
#   ./build.sh --install-local          # 不打包，直接 appcenter-cli install-local
#   ./build.sh --install                # 打包 + install-fpk
#   ./build.sh --clean                  # 清理 build/ 与 dist/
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
DO_INSTALL_LOCAL=0
AUTOSTART="yes"
VOLUME=1
CLEAN=0
SIGN=0
KEY=""
CERT=""

usage() { sed -n '2,10p' "${BASH_SOURCE[0]}"; }

while [ $# -gt 0 ]; do
    case "$1" in
        --appname) APPNAME="${2:?}"; shift 2 ;;
        --version) VERSION="${2:?}"; shift 2 ;;
        --install) DO_INSTALL=1; shift ;;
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

# 统一权限：打包时 600 会让应用内文件不可读
find "${STAGE}" -type d -exec chmod 755 {} + 2>/dev/null || true
find "${STAGE}" -type f -exec chmod 644 {} + 2>/dev/null || true
chmod 755 "${STAGE}"/cmd/* 2>/dev/null || true
chmod 644 "${STAGE}/manifest" 2>/dev/null || true
chmod 644 "${STAGE}"/config/* 2>/dev/null || true
chmod 644 "${STAGE}"/app/ui/config 2>/dev/null || true

echo "==> 构建目录: ${STAGE}"
if [ "${DO_INSTALL_LOCAL}" = "1" ]; then
    echo "==> appcenter-cli install-local -d ${STAGE} -v ${VOLUME} --autostart ${AUTOSTART}"
    exec sudo -n "${APPCENTER_CLI}" install-local -d "${STAGE}" -v "${VOLUME}" --autostart "${AUTOSTART}"
fi

[ -x "${FNPACK}" ] || { echo "找不到 fnpack: ${FNPACK}" >&2; exit 1; }
mkdir -p "${DIST}"
if [ "${SIGN}" = "1" ]; then
    _sign_args=()
    [ -n "${KEY}" ] && _sign_args+=(--key "${KEY}")
    [ -n "${CERT}" ] && _sign_args+=(--cert "${CERT}")
    ( cd "${STAGE}" && sudo -n "${FNPACK}" build -d "${STAGE}" "${_sign_args[@]}" )
else
    ( cd "${STAGE}" && sudo -n "${FNPACK}" build --nosign -d "${STAGE}" )
fi
FPK="$(ls -1 "${STAGE}"/*.fpk 2>/dev/null | head -n 1)"
if [ -z "${FPK}" ]; then
    echo "打包失败：未生成 .fpk" >&2
    exit 1
fi
cp "${FPK}" "${DIST}/"
sudo -n rm -f "${FPK}"
echo "==> 已生成: ${DIST}/$(basename "${FPK}")"

if [ "${DO_INSTALL}" = "1" ]; then
    echo "==> appcenter-cli install-fpk"
    sudo -n "${APPCENTER_CLI}" install-fpk "${DIST}/$(basename "${FPK}")" --autostart "${AUTOSTART}"
fi
