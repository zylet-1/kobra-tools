#!/bin/sh
# Kobra Tools: installs seven Rinkhals apps at once
# (kobra-sleep, stl-autoprint, kobra-panel, kobra-files, kobra-temps,
#  kobra-ace, kobra-notify)

beep() {
    echo 1 > /sys/class/pwm/pwmchip0/pwm0/enable 2>/dev/null
    usleep $(($1 * 1000)) 2>/dev/null
    echo 0 > /sys/class/pwm/pwmchip0/pwm0/enable 2>/dev/null
}

UPDATE_PATH="/useremain/update_swu"
APPS_ROOT=/useremain/home/rinkhals/apps

mkdir -p $APPS_ROOT

for APP in kobra-sleep stl-autoprint kobra-panel kobra-files kobra-temps kobra-ace kobra-notify; do
    SRC=$UPDATE_PATH/$APP
    if [ ! -f $SRC/app.sh ]; then
        echo "App $APP missing from the package, skipping"
        continue
    fi
    DEST=$APPS_ROOT/$APP
    mkdir -p $DEST
    cp -r $SRC/* $DEST/
    chmod +x $DEST/app.sh
    # enable the app right away (takes effect after a printer restart)
    touch $DEST/.enabled
    touch $APPS_ROOT/$APP.enabled
    rm -f $DEST/.disabled $APPS_ROOT/$APP.disabled
    echo "Installed $APP"
done

beep 500
