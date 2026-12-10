#!/usr/bin/env bash
# Registers the school Wi-Fi (GC_free_WiFi: WPA2-Enterprise, EAP-TTLS/PAP, a school account) on the Pi:
#   ssh -t fitmate-admin@<pi> "sudo bash fitmate/tools/add_school_wifi.sh"
# The account is typed here only: kept in NetworkManager's root-only file, never on a command line or in a log.
# The server's certificate is NOT checked (the school's own CA is on neither the Pi nor the PC).
# The phone's hotspot stays saved and is preferred (priority 0 > -10): live.py's PC reaches the Pi there.
set -u
SSID=GC_free_WiFi
FILE=/etc/NetworkManager/system-connections/$SSID.nmconnection
LOG=/home/fitmate-admin/fitmate/logs/wifi_test.log
esc() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/^ /\\s/'; }  # as NetworkManager's keyfile wants it
keyfile() {  # $1 account, $2 password
    cat <<END
[connection]
id=$SSID
uuid=$(cat /proc/sys/kernel/random/uuid)
type=wifi
autoconnect-priority=-10

[wifi]
mode=infrastructure
ssid=$SSID

[wifi-security]
key-mgmt=wpa-eap

[802-1x]
eap=ttls;
identity=$(esc "$1")
password=$(esc "$2")
phase2-auth=pap

[ipv4]
method=auto

[ipv6]
method=auto
END
}
[ "${1:-}" = --print ] && { keyfile "$2" "$3"; exit; }  # for checking the format, with made-up values

[ "$(id -u)" = 0 ] || { echo "sudo로 실행하세요."; exit 1; }
echo "주의: 서버 인증서를 확인하지 않고 $SSID 에 로그인합니다."
read -rp "학교 아이디: " ID
IFS= read -rsp "학교 비밀번호(화면에 안 보임): " PW; echo
[ -n "$ID" ] && [ -n "$PW" ] || { echo "비어 있어서 그만둡니다."; exit 1; }
[ -e "$FILE" ] && echo "이미 있던 $SSID 설정을 새로 씁니다."
(umask 077; keyfile "$ID" "$PW" > "$FILE")
unset PW
nmcli connection load "$FILE" && nmcli -t -f NAME connection show | grep -qx "$SSID" || { echo "등록 실패"; exit 1; }
echo "등록됨: $SSID (핫스팟이 있으면 핫스팟을 먼저 씀)"

read -rp "지금 접속 시험을 할까요? 약 1분 끊겼다가 원래 와이파이로 돌아옵니다 [y/N] " A
[[ $A == [yY] ]] || exit 0
BACK=$(nmcli -t -f UUID,DEVICE connection show --active | sed -n 's/:wlan0$//p')
cat > /run/wifi_test.sh <<END
sleep 2
{
  date '+%F %T 시험 시작'
  if nmcli -w 40 connection up $SSID; then
    echo "주소: \$(nmcli -g IP4.ADDRESS device show wlan0)"
    echo "인터넷: \$(nmcli networking connectivity check)"
  fi
  for i in 1 2 3 4 5 6; do nmcli -w 30 connection up $BACK && break; sleep 5; done
  date '+%F %T 시험 끝'
} > $LOG 2>&1
chown fitmate-admin: $LOG
END
systemd-run --quiet --collect bash /run/wifi_test.sh && echo "시험 시작함. 이 창은 끊겨도 됩니다. 결과: $LOG"
