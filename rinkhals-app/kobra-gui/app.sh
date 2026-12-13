if [ "$1" = "version" ]; then echo 1.2.0; exit 0; fi

source /useremain/rinkhals/.current/tools.sh

APP_ROOT=$(dirname $(realpath $0))
PID_FILE=$APP_ROOT/run/kobra-gui.pid

status() {
    # Report the PID(s) as the second argument, like the bundled Rinkhals
    # apps do (get_by_name + report_status $APP_STATUS_STARTED "$PIDS"),
    # otherwise Manage apps shows empty CPU/memory for this app.
    PIDS=""
    if [ -f "$PID_FILE" ]; then
        PID=$(cat "$PID_FILE" 2>/dev/null)
        if [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; then
            PIDS="$PID"
        fi
    fi
    if [ -z "$PIDS" ]; then
        # get_by_name matches against ps output, which truncates the
        # command line before "kobra_gui.py", so scan /proc instead.
        for d in /proc/[0-9]*; do
            if [ "${d#/proc/}" != "$$" ] && grep -q "kobra_gui.py" "$d/cmdline" 2>/dev/null; then
                PIDS="$PIDS ${d#/proc/}"
            fi
        done
        PIDS=$(echo $PIDS)
    fi
    if [ -z "$PIDS" ]; then
        report_status $APP_STATUS_STOPPED
    else
        report_status $APP_STATUS_STARTED "$PIDS"
    fi
}

start() {
    log "Starting Kobra GUI on port 7137"
    mkdir -p $APP_ROOT/run
    nohup python $APP_ROOT/kobra_gui.py > $APP_ROOT/run/kobra-gui.log 2>&1 &
    echo $! > "$PID_FILE"
}

stop() {
    if [ -f "$PID_FILE" ]; then
        kill $(cat "$PID_FILE") 2>/dev/null
        rm -f "$PID_FILE"
    fi
    # Restore the stock touchscreen colors when the app is stopped/disabled.
    # Best effort: it defers by itself while a print is running, and a reboot
    # always boots the stock UI anyway.
    log "Restoring stock touchscreen theme"
    python $APP_ROOT/kobra_gui.py --restore-screen >> $APP_ROOT/run/kobra-gui.log 2>&1
}

case "$1" in
    status) status ;;
    start) start ;;
    stop) stop ;;
    *) echo "Usage: $0 {status|start|stop|version}" >&2; exit 1 ;;
esac
