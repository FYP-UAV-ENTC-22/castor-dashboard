import QtQuick
import QtQuick.Controls.Basic
import "."
Rectangle {
    id: c
    property var h: ({})
    property bool selected: false
    signal picked
    readonly property bool up: c.h.ms !== undefined
    readonly property var rows: !c.up ? [] : [
        ["Wi-Fi", c.h.wifi, ""],
        ["Temperature", c.h.temp, c.h.tempState],
        ["Power", c.h.throttled || (c.h.throttledPast ? "earlier: " + c.h.throttledPast : "OK"), c.h.throttled ? "warn" : ""],
        ["Disk", c.h.disk, c.h.diskState],
        ["Up", c.h.uptime, ""],
        ["Stack", c.h.stack, c.h.stackState],
        ["Images", c.h.tag ? c.h.tag + (c.h.rev ? "  " + c.h.rev : "") : c.h.rev, ""],
        ["Robot", c.h.robot ? c.h.robot + (c.h.fc ? ", FC link " + c.h.fc : "") : "", ""],
        ["Update gate", c.h.gate, c.h.gateState],
        ["Last deploy", c.h.deploy, ""]]
    color: T.panel; radius: 4; clip: true
    border.color: c.selected ? T.lineHi : T.line; border.width: c.selected ? 2 : 1
    Rectangle { width: parent.width; height: 4; radius: 2; color: c.h.color || T.faint }
    MouseArea { anchors.fill: parent; onClicked: c.picked() }
    Column { x: 14; y: 12; width: parent.width - 28; spacing: 3
        Item { width: parent.width; height: 24
            Label_ { text: c.h.title || ""; font.pixelSize: 17; font.weight: Font.DemiBold; height: 24 }
            Row { anchors.right: parent.right; spacing: 6; height: 24
                Rectangle { width: 10; height: 10; radius: 5; anchors.verticalCenter: parent.verticalCenter; color: T.state(c.h.state) }
                Label_ { text: c.h.status || ""; color: T.dim; font.pixelSize: 13; height: 24; width: Math.min(implicitWidth, c.width - 130) } } }
        Label_ { width: parent.width; text: (c.h.user || "") + "@" + (c.h.host || "") + (c.h.ip ? "   " + c.h.ip : ""); color: T.dim; font.pixelSize: 12 }
        Rectangle { width: parent.width; height: 1; color: T.line }
        Repeater { model: c.rows
            Item { required property var modelData; width: parent.width; height: 18
                Label_ { text: modelData[0]; color: T.dim; font.pixelSize: 13; height: 18 }
                Label_ { anchors.right: parent.right; width: parent.width - 92; height: 18; horizontalAlignment: Text.AlignRight
                    text: modelData[1] || "--"; font.pixelSize: 13; color: modelData[2] && modelData[2] !== "good" ? T.state(modelData[2]) : T.text } } }
        Item { visible: c.up && !!c.h.hasKey; width: parent.width; height: 18
            readonly property bool add: !c.h.note && c.h.hasKey === "no"
            Label_ { text: "Laptop key"; color: T.dim; font.pixelSize: 13; height: 18 }
            Label_ { anchors.right: parent.right; width: parent.width - 92; height: 18; horizontalAlignment: Text.AlignRight; font.pixelSize: 13
                text: c.h.note ? c.h.note : parent.add ? "missing: add it" : "on this Pi"
                color: c.h.note ? T.state(c.h.noteState) : parent.add ? T.primary : T.text; font.underline: parent.add
                MouseArea { anchors.fill: parent; enabled: parent.parent.add; cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                    onClicked: gcs.fleetAccess(c.h.name, "") } } }
        Rectangle { visible: (c.h.containers || []).length > 0; width: parent.width; height: 1; color: T.line }
        Repeater { model: c.h.containers || []
            Item { required property var modelData; width: parent.width; height: 18
                Rectangle { width: 8; height: 8; radius: 4; anchors.verticalCenter: parent.verticalCenter
                    color: T.state(modelData.state === "running" ? "good" : modelData.state === "exited" || modelData.state === "dead" ? "bad" : "warn") }
                Label_ { x: 14; height: 18; text: modelData.short; font.pixelSize: 13 }
                Label_ { anchors.right: parent.right; height: 18; text: modelData.state === "running" ? (modelData.rev || modelData.image.split(":").pop()) : modelData.status
                    color: T.dim; font.pixelSize: 12 } } }
        Column { visible: !!c.h.fingerprint; width: parent.width; spacing: 6
            Label_ { width: parent.width; wrapMode: Text.WrapAnywhere; elide: Text.ElideNone; font.pixelSize: 12; color: T.dim
                text: "Its ed25519 key: " + (c.h.fingerprint || "") + ". Trust it only if it matches the Pi." }
            Btn { text: "Trust this key"; onClicked: gcs.fleetTrust(c.h.name, c.h.fingerprint) } }
        Column { visible: !!c.h.needsPassword || (!c.up && !!c.h.note); width: parent.width; spacing: 6
            Label_ { visible: !!c.h.needsPassword; width: parent.width; wrapMode: Text.WordWrap; elide: Text.ElideNone; font.pixelSize: 12; color: T.dim
                text: "No key of this laptop works here. Enter " + (c.h.user || "") + "'s password once to add this laptop's key." }
            Row { visible: !!c.h.needsPassword; spacing: 6
                Field { id: pw; width: c.width - 34 - give.width; echoMode: TextInput.Password; placeholderText: "Password"; onAccepted: give.clicked() }
                Btn { id: give; text: "Add key"; enabled: pw.text !== ""; onClicked: { gcs.fleetAccess(c.h.name, pw.text); pw.text = "" } } }
            Label_ { visible: !!c.h.note; width: parent.width; font.pixelSize: 12; color: T.state(c.h.noteState); text: c.h.note || "" } }
    }
}
