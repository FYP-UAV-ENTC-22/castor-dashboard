import QtQuick
import "."
Combo { id: b; property string key
    function pick() { currentIndex = Math.max(0, model.findIndex(x => x.value === gcs.conf[key])) }
    Component.onCompleted: pick(); onModelChanged: pick()
    Connections { target: gcs; function onCfgChanged() { b.pick() } }
    onActivated: gcs.saveCfg({ [key]: currentValue }) }
