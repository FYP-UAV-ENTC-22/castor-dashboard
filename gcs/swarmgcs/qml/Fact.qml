import QtQuick
import "."
// Text field bound to one setting. Applies when editing ends, like the settings pages of QGC.
Field {
    id: f
    property string key
    property int index: -1
    property string error: ""
    function current() { const v = gcs.conf[key]; return String(index < 0 ? v : v[index]) }
    text: current()
    onEditingFinished: {
        if (text !== current()) { let v = text; if (index >= 0) { v = Array.from(gcs.conf[key]); v[index] = text }
            error = gcs.saveCfg({ [key]: v }) }
        text = Qt.binding(current)
    }
    onTextEdited: error = ""
    Label_ { visible: f.error !== ""; text: f.error; color: T.state("bad"); font.pixelSize: T.small; anchors { right: parent.right; top: parent.bottom } }
}
