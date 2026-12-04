import QtQuick
import "."
// A link that asks once more, like ConfirmBtn.
Link {
    id: b
    property string ask: "sure?"
    property string label
    property bool armed: false
    signal confirmed
    text: armed ? ask : label; color: armed ? T.state("warn") : T.primary
    onClicked: { if (armed) { armed = false; confirmed() } else { armed = true; t.restart() } }
    Timer { id: t; interval: 4000; onTriggered: b.armed = false }
}
