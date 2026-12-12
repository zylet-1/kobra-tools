if [ "$1" = "version" ]; then echo 1.0; exit 0; fi

source /useremain/rinkhals/.current/tools.sh

APP_ROOT=$(dirname $(realpath $0))
PID_FILE=$APP_ROOT/run/kobra-ace.pid

status() {
    if [ -f "$PID_FILE" ] && kill -0 $(cat "$PID_FILE") 2>/dev/null; then
        report_status $APP_STATUS_STARTED
    else
        report_status $APP_STATUS_STOPPED
    fi
}

start() {
    log "Starting Kobra ACE on port 7135"
    mkdir -p $APP_ROOT/run
    nohup python $APP_ROOT/kobra_ace.py > $APP_ROOT/run/kobra-ace.log 2>&1 &
    echo $! > "$PID_FILE"
}

stop() {
    if [ -f "$PID_FILE" ]; then
        kill $(cat "$PID_FILE") 2>/dev/null
        rm -f "$PID_FILE"
    fi
}

case "$1" in
    status) status ;;
    start) start ;;
    stop) stop ;;
    *) echo "Usage: $0 {status|start|stop|version}" >&2; exit 1 ;;
esac
