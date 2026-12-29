#!/usr/bin/env bash
# Run the tests on the code in this folder, in Docker containers.
# See tests/README.md.
#
#   tests/run.sh                       the normal tests
#   tests/run.sh browser               the app in a real browser
#   tests/run.sh offline               the first start, without internet
#   tests/run.sh install               the plugins' real installers
#   tests/run.sh install-debian        the same, without Docker's image
#   tests/run.sh hardware [radio] [gps] [sdr]
#                                      real devices
#
# Other arguments go to pytest: tests/run.sh -k fading
# Set IMAGE to use an image other than the one the app runs on.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
playwright=1.49.0

part=normal
case "${1:-}" in
    browser|offline|install|install-debian|hardware) part="$1"; shift ;;
esac

fail() { echo "$*" >&2; exit 2; }

if [ "$part" != install-debian ]; then
    image="${IMAGE:-$(docker inspect -f '{{.Image}}' hamradio_app \
        2>/dev/null || true)}"
    [ -n "$image" ] || fail "No hamradio_app container found. Start" \
        "the app once, or name its image: IMAGE=<image> tests/run.sh"
fi

# The code is copied, so the tests cannot change this folder. Your
# data folder is left out.
copy='
    set -e
    mkdir /tmp/app /tmp/tools
    cd /src
    tar -c --exclude=./data --exclude=./.git --exclude=./.env \
        --exclude=__pycache__ --exclude=.installed . |
        tar -x -C /tmp/app
    cd /tmp/app
    export PYTHONPATH=/tmp/tools PYTHONDONTWRITEBYTECODE=1
    pytest() {
        python -m pip install -q --no-cache-dir \
            --disable-pip-version-check --target /tmp/tools \
            -r requirements-dev.txt ${EXTRA:-}
        python -m pytest -p no:cacheprovider "$@"
    }
'

# in_image "docker options" pytest-arguments...
in_image() {
    local options="$1"; shift
    # shellcheck disable=SC2086
    docker run --rm $options -v "$repo:/src:ro" --entrypoint bash \
        "$image" -c "$copy"' pytest "$@"' bash "$@"
}

# A setting from the environment, .env, or the default
setting() {
    local value="${!1:-}"
    if [ -z "$value" ] && [ -f "$repo/.env" ]; then
        value="$(sed -n "s/^$1=\([^ #]*\).*/\1/p" "$repo/.env" |
            tr -d "\r\"'" | tail -1)"
    fi
    echo "${value:-$2}"
}

sdr_connected() {
    local id
    for id in /sys/bus/usb/devices/*/idVendor; do
        [ -e "$id" ] && [ "$(cat "$id")" = 0bda ] &&
            grep -qE '^28(32|38)$' "${id%Vendor}Product" && return 0
    done
    return 1
}

hardware() {
    local radio gps wanted="" found="" options="" tests="" name args=()
    radio="$(setting RADIO_PORT /dev/ttyUSB1)"
    gps="$(setting GPS_SERIAL_PORT /dev/ttyAMA0)"
    while [ $# -gt 0 ]; do
        case "$1" in
            radio|gps|sdr) wanted="$wanted $1" ;;
            *) args+=("$1") ;;
        esac
        shift
    done

    [ -z "$(docker ps -q --filter 'name=^/?(hamradio_app|rigctld)$')" ] ||
        fail "The app is using the devices. Stop it first with" \
            "'docker compose stop', and start it again afterwards."

    if [ -e "$radio" ]; then
        found="$found radio"; echo "Radio: $radio"
    else
        echo "Radio: nothing on $radio (RADIO_PORT)"
    fi
    if [ -e "$gps" ]; then
        found="$found gps"; echo "GPS:   $gps"
    else
        echo "GPS:   nothing on $gps (GPS_SERIAL_PORT)"
    fi
    if sdr_connected; then
        found="$found sdr"; echo "SDR:   RTL-SDR"
    else
        echo "SDR:   no RTL-SDR"
    fi

    for name in ${wanted:-$found}; do
        [[ "$found " = *" $name "* ]] || fail "No $name found."
        tests="${tests:+$tests or }test_$name"
        case "$name" in
            radio) options="$options --device $radio" ;;
            gps) options="$options --device $gps" ;;
            sdr) options="$options --device /dev/bus/usb" ;;
        esac
    done
    [ -n "$tests" ] || fail "No devices to test."
    # Several devices are one value, so not part of the options
    export REAL_DEVICES="${wanted:-$found}"

    in_image "$options
        -e RADIO_PORT=$radio
        -e RADIO_MODEL=$(setting RADIO_MODEL 1036)
        -e RADIO_BAUD_RATE=$(setting RADIO_BAUD_RATE 38400)
        -e GPS_SERIAL_PORT=$gps
        -e GPS_BAUD_RATE=$(setting GPS_BAUD_RATE 9600)
        -e SDR_DEVICE_INDEX=$(setting SDR_DEVICE_INDEX 0)
        --env REAL_DEVICES" \
        tests/test_devices.py -m 'not simulated' -k "$tests" \
        ${args[@]+"${args[@]}"}
}

case "$part" in
normal)
    in_image "" "$@"
    ;;
install)
    in_image "" tests/install "$@"
    ;;
install-debian)
    # The steps in README.md, on a system without anything
    docker run --rm -v "$repo:/src:ro" --entrypoint bash \
        "${IMAGE:-debian:bookworm-slim}" -c "$copy"'
        rm -f /.dockerenv
        export DEBIAN_FRONTEND=noninteractive
        echo "Installing the packages in README.md..."
        sed -n "/^<!-- tests\/run.sh install-debian/,/^\`\`\`$/p" README.md |
            grep -v "^<!--\|^\`\`\`" | sed "s/sudo //" > /tmp/packages
        grep -q "apt-get install" /tmp/packages
        bash -e /tmp/packages > /tmp/log 2>&1 ||
            { tail -30 /tmp/log; exit 1; }
        python3 -m venv /tmp/venv
        . /tmp/venv/bin/activate
        pip install -q -r requirements.txt
        pytest "$@"' bash tests/install "$@"
    ;;
offline)
    # Start the whole app as Docker does, but without a network
    docker run --rm --network none -e USE_MOCK_DEVICES=true \
        -v "$repo:/src:ro" --entrypoint bash "$image" -c "$copy"'
        docker-entrypoint.sh python app.py > /tmp/log 2>&1 &
        failed() { tail -40 /tmp/log; echo "FAILED: $1"; exit 1; }
        until python healthcheck.py > /dev/null 2>&1; do
            kill -0 $! 2> /dev/null || failed "the app stopped"
            [ $SECONDS -lt 180 ] || failed "no answer in 3 minutes"
            sleep 1
        done
        for plugin in plugins/implementations/*/installer.py; do
            [ -e "$(dirname "$plugin")/.installed" ] ||
                failed "$plugin did not finish"
        done
        echo "PASSED: started in $SECONDS seconds with every plugin"'
    ;;
browser)
    # The tests and the browser share a network of their own
    browser="$(docker run -d --rm --init --shm-size=1g \
        "mcr.microsoft.com/playwright/python:v$playwright-noble" \
        bash -c "pip install -q --break-system-packages \
            playwright==$playwright &&
            exec playwright run-server --port 3000")"
    trap 'docker stop -t 2 "$browser" > /dev/null' EXIT
    in_image "--network container:$browser
        -e BROWSER=ws://localhost:3000/
        -e EXTRA=playwright==$playwright" tests/browser "$@"
    ;;
hardware)
    hardware "$@"
    ;;
esac
