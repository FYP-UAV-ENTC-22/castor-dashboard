import QtQuick
import "."
// A button that asks once more: the first click changes its text, a second within 4 s does it.
Btn {
    id: b
    property string ask: "Sure?"
    property string label
    property bool armed: false
    signal confirmed
    text: armed ? ask : label
    onClicked: { if (armed) { armed = false; confirmed() } else { armed = true; t.restart() } }
    Timer { id: t; interval: 4000; onTriggered: b.armed = false }
}
