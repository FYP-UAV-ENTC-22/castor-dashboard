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
        ["Robot", c.h.robot ? c.h.robot + (c.h.fc ? ", FC " + c.h.fc : "") : "", ""],
        ["Update gate", c.h.gate, c.h.gateState],
        // castor-update's own status while it runs or after it failed; else the deployment log
        ["Last deploy", c.h.update && c.h.update.indexOf("ok") !== 0 ? c.h.update : c.h.deploy,
         (c.h.update || "").indexOf("failed") === 0 ? "bad" : (c.h.update || "").indexOf("running") === 0 ? "warn" : ""]]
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
        Item { visible: c.up && !!c.h.team; width: parent.width; height: 18
            Label_ { text: "Team keys"; color: T.dim; font.pixelSize: 13; height: 18 }
            Label_ { anchors.right: parent.right; width: parent.width - 92; height: 18; horizontalAlignment: Text.AlignRight; font.pixelSize: 13
                text: c.h.team || ""; color: c.h.teamState && c.h.teamState !== "good" ? T.state(c.h.teamState) : T.text } }
        // listens on the FC's serial port for a few seconds; the port is opened read-only (pi/fc-check)
        Item { visible: c.up && !!c.h.robot; width: parent.width; height: 18
            readonly property bool busy: c.h.fcCheck === "listening..."
            Label_ { text: "FC check"; color: T.dim; font.pixelSize: 13; height: 18 }
            Label_ { id: fcgo; anchors.right: parent.right; height: 18; font.pixelSize: 13; visible: !parent.busy
                text: c.h.fcCheck ? "again" : "listen"; color: T.primary; font.underline: true
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: gcs.fleetFcCheck(c.h.name) } }
            Label_ { anchors.right: fcgo.visible ? fcgo.left : parent.right; anchors.rightMargin: fcgo.visible ? 8 : 0; height: 18
                width: parent.width - 92 - (fcgo.visible ? fcgo.implicitWidth + 8 : 0); horizontalAlignment: Text.AlignRight; font.pixelSize: 13
                text: c.h.fcCheck || "read-only"
                color: !c.h.fcCheck ? T.faint : c.h.fcCheckState && c.h.fcCheckState !== "good" ? T.state(c.h.fcCheckState) : T.text } }
        // a Pi that answers but is not set up for releases (new, or the old checkout install)
        Column { id: su; visible: c.up && !c.h.ready; width: parent.width; spacing: 6
            Rectangle { width: parent.width; height: 1; color: T.line }
            Label_ { width: parent.width; wrapMode: Text.WordWrap; elide: Text.ElideNone; font.pixelSize: 12; color: T.dim
                text: "Set up for releases (sudo, once): Docker, robot.yaml as " + (c.h.title || "") + ", folders, the boot unit." }
            Row { spacing: 6
                Field { id: spw; width: c.width - 34 - sbtn.width; echoMode: TextInput.Password; placeholderText: (c.h.user || "") + "'s password"
                    onAccepted: if (sbtn.enabled) sbtn.clicked() }
                Btn { id: sbtn; text: "Set up"; enabled: spw.text !== ""; onClicked: { gcs.fleetSetup(c.h.name, spw.text, rep.on); spw.text = "" } } }
            Chip { id: rep; visible: !!c.h.robot; y: 0; text: rep.on ? "Replace its robot.yaml: yes" : "Replace its robot.yaml: no"; onClicked: rep.on = !rep.on } }
        Rectangle { visible: !su.visible && (c.h.containers || []).length > 0; width: parent.width; height: 1; color: T.line }
        Repeater { model: su.visible ? [] : c.h.containers || []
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
