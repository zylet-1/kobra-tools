#!/bin/sh
# Kobra Tools: installs eight Rinkhals apps at once
# (kobra-sleep, stl-autoprint, kobra-panel, kobra-files, kobra-temps,
#  kobra-ace, kobra-notify, kobra-gui)
#
# NOTE: the printer firmware only runs this installer when the package is
# copied to the USB drive as aGVscF9zb3Nf/update.swu (exactly that name).
# A file left as app-kobra-tools-*.swu will never be installed.

beep() {
    echo 1 > /sys/class/pwm/pwmchip0/pwm0/enable 2>/dev/null
    usleep $(($1 * 1000)) 2>/dev/null
    echo 0 > /sys/class/pwm/pwmchip0/pwm0/enable 2>/dev/null
}

UPDATE_PATH="/useremain/update_swu"
# Some firmware versions extract setup.tar.gz into a nested update_swu dir
if [ ! -f "$UPDATE_PATH/kobra-sleep/app.sh" ] && [ -f "$UPDATE_PATH/update_swu/kobra-sleep/app.sh" ]; then
    UPDATE_PATH="$UPDATE_PATH/update_swu"
fi
APPS_ROOT=/useremain/home/rinkhals/apps

mkdir -p $APPS_ROOT

INSTALLED=0
for APP in kobra-sleep stl-autoprint kobra-panel kobra-files kobra-temps kobra-ace kobra-notify kobra-gui; do
    SRC=$UPDATE_PATH/$APP
    if [ ! -f $SRC/app.sh ]; then
        echo "App $APP missing from the package, skipping"
        continue
    fi
    DEST=$APPS_ROOT/$APP
    # stop a running copy first so the new version can take over
    if [ -f $DEST/app.sh ]; then
        $DEST/app.sh stop 2>/dev/null
    fi
    mkdir -p $DEST
    cp -r $SRC/* $DEST/
    chmod +x $DEST/app.sh
    # enable the app right away and on every boot
    touch $DEST/.enabled
    touch $APPS_ROOT/$APP.enabled
    rm -f $DEST/.disabled $APPS_ROOT/$APP.disabled
    # start it now, no printer restart needed
    $DEST/app.sh start 2>/dev/null
    INSTALLED=$((INSTALLED + 1))
    echo "Installed $APP"
done

echo "Kobra Tools: installed $INSTALLED apps"
if grep -q ' /mnt/udisk ' /proc/mounts 2>/dev/null; then
    echo "Kobra Tools: installed $INSTALLED apps" >> /mnt/udisk/kobra-tools-install.log 2>/dev/null
fi

beep 500
