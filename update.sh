#!/bin/sh
# Kobra Tools: instaluje trzy aplikacje Rinkhals naraz
# (kobra-sleep, stl-autoprint, kobra-panel)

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
        echo "Brak aplikacji $APP w pakiecie, pomijam"
        continue
    fi
    DEST=$APPS_ROOT/$APP
    mkdir -p $DEST
    cp -r $SRC/* $DEST/
    chmod +x $DEST/app.sh
    # wlacz aplikacje od razu (dziala po restarcie drukarki)
    touch $DEST/.enabled
    touch $APPS_ROOT/$APP.enabled
    rm -f $DEST/.disabled $APPS_ROOT/$APP.disabled
    echo "Zainstalowano $APP"
done

beep 500
