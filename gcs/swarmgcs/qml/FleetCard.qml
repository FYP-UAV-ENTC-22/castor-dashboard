import QtQuick
import QtQuick.Controls.Basic
import "."
// One Pi. A click opens its own view (PiView); there the same card stands beside its components.
Rectangle {
    id: c
    property var h: ({})
    property bool open: false        // shown in the Pi's own view
    signal picked
    readonly property bool up: c.h.ms !== undefined
    readonly property int row: 17
    readonly property var rows: !c.up ? [] : [
        ["Wi-Fi signal", c.h.wifi, c.h.wifiState],
        ["Temperature", c.h.temp, c.h.tempState],
        ["Power", c.h.throttled || (c.h.throttledPast ? "earlier: " + c.h.throttledPast : "OK"), c.h.throttled ? "warn" : ""],
        ["Disk", c.h.disk, c.h.diskState],
        ["Up", c.h.uptime, ""],
        ["Stack", c.h.stack, c.h.stackState],
        ["Robot", c.h.robot ? c.h.robot + (c.h.fc ? ", FC " + c.h.fc : "") : "", ""],
        ["Update gate", c.h.gate, c.h.gateState],
        // castor-update's own status while it runs or after it failed; else the deployment log
        ["Last deploy", c.h.update || c.h.deploy, (c.h.update || "").indexOf("failed") === 0 ? "bad" : c.h.update ? "warn" : ""]]
    function labelClicked() { if (!c.open) c.picked() }
    implicitHeight: col.implicitHeight + 24
    color: !c.open && hov.hovered ? T.panelHead : T.panel; radius: 4; clip: true
    border.color: hov.hovered && !c.open ? T.lineHi : T.line
    HoverHandler { id: hov }
    Rectangle { width: parent.width; height: 4; radius: 2; color: c.h.color || T.faint }
    MouseArea { anchors.fill: parent; enabled: !c.open; cursorShape: c.open ? Qt.ArrowCursor : Qt.PointingHandCursor; onClicked: c.picked() }
    Column { id: col; x: 12; y: 12; width: parent.width - 24; spacing: 3
        Item { width: parent.width; height: 20
            Label_ { text: c.h.title || ""; font.pixelSize: T.value; font.weight: Font.DemiBold; height: 20 }
            Row { anchors.right: parent.right; spacing: 6; height: 20
                Rectangle { width: 9; height: 9; radius: 5; anchors.verticalCenter: parent.verticalCenter; color: T.state(c.h.state) }
                Label_ { text: c.h.status || ""; color: T.dim; font.pixelSize: T.small; height: 20; width: Math.min(implicitWidth, c.width - 120) } } }
        Item { width: parent.width; height: 15
            Label_ { width: parent.width - (tl.visible ? tl.width + 8 : 0); height: 15; text: (c.h.user || "") + "@" + (c.h.host || "") + (c.h.ip ? "   " + c.h.ip : ""); color: T.dim; font.pixelSize: T.small }
            Link { id: tl; visible: c.up; anchors.right: parent.right; height: 15; text: "terminal"; onClicked: gcs.termOpen(c.h.name) } }
        Rectangle { width: parent.width; height: 1; color: T.line }
        Repeater { model: c.rows.length
            Item { id: r; required property int index; readonly property var m: c.rows[index] || ["", "", ""]; width: parent.width; height: c.row
                Label_ { text: r.m[0]; color: T.dim; font.pixelSize: T.small; height: c.row }
                Label_ { anchors.right: parent.right; width: parent.width - 84; height: c.row; horizontalAlignment: Text.AlignRight
                    text: r.m[1] || "--"; font.pixelSize: T.small; color: r.m[2] && r.m[2] !== "good" ? T.state(r.m[2]) : T.text } } }
        Item { visible: c.up && !!c.h.hasKey; width: parent.width; height: c.row
            Label_ { text: "Laptop key"; color: T.dim; font.pixelSize: T.small; height: c.row }
            Label_ { visible: c.h.hasKey !== "no"; anchors.right: parent.right; height: c.row; font.pixelSize: T.small; text: "on this Pi" }
            Link { visible: c.h.hasKey === "no"; anchors.right: parent.right; height: c.row; text: "missing: add it"; onClicked: gcs.fleetAccess(c.h.name, "") } }
        Item { visible: c.up && !!c.h.team; width: parent.width; height: c.row
            Label_ { text: "Team keys"; color: T.dim; font.pixelSize: T.small; height: c.row }
            Label_ { anchors.right: parent.right; width: parent.width - 84; height: c.row; horizontalAlignment: Text.AlignRight; font.pixelSize: T.small
                text: c.h.team || ""; color: c.h.teamState && c.h.teamState !== "good" ? T.state(c.h.teamState) : T.text } }
        // listens on the FC's serial port for a few seconds; the port is opened read-only (pi/fc-check)
        Item { visible: c.up && !!c.h.robot; width: parent.width; height: c.row
            readonly property bool busy: c.h.fcCheck === "listening..."
            Label_ { text: "FC check"; color: T.dim; font.pixelSize: T.small; height: c.row }
            Link { id: fcgo; anchors.right: parent.right; height: c.row; visible: !parent.busy; text: c.h.fcCheck ? "again" : "listen"; onClicked: gcs.fleetFcCheck(c.h.name) }
            Label_ { anchors.right: fcgo.visible ? fcgo.left : parent.right; anchors.rightMargin: fcgo.visible ? 8 : 0; height: c.row
                width: parent.width - 84 - (fcgo.visible ? fcgo.width + 8 : 0); horizontalAlignment: Text.AlignRight; font.pixelSize: T.small
                text: c.h.fcCheck || "read-only"
                color: !c.h.fcCheck ? T.faint : c.h.fcCheckState && c.h.fcCheckState !== "good" ? T.state(c.h.fcCheckState) : T.text } }
        // a Pi that answers but is not set up for releases (new, or the old checkout install)
        Column { id: su; visible: c.up && !c.h.ready; width: parent.width; spacing: 6
            Rectangle { width: parent.width; height: 1; color: T.line }
            Label_ { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: T.small; color: T.dim
                text: "Set up for releases (sudo, once): Docker, robot.yaml as " + (c.h.title || "") + ", folders, the boot unit." }
            Row { spacing: 6
                Field { id: spw; width: c.width - 30 - sbtn.width; echoMode: TextInput.Password; placeholderText: (c.h.user || "") + "'s password"
                    onAccepted: if (sbtn.enabled) sbtn.clicked() }
                Btn { id: sbtn; text: "Set up"; enabled: spw.text !== ""; onClicked: { gcs.fleetSetup(c.h.name, spw.text, rep.on); spw.text = "" } } }
            Chip { id: rep; visible: !!c.h.robot; y: 0; text: rep.on ? "Replace its robot.yaml: yes" : "Replace its robot.yaml: no"; onClicked: rep.on = !rep.on } }
        Rectangle { visible: !c.open && !su.visible && (c.h.containers || []).length > 0; width: parent.width; height: 1; color: T.line }
        Repeater { model: c.open || su.visible ? 0 : (c.h.containers || []).length
            Item { id: k; required property int index; readonly property var m: (c.h.containers || [])[index] || ({}); width: parent.width; height: c.row
                Rectangle { width: 7; height: 7; radius: 4; anchors.verticalCenter: parent.verticalCenter; color: T.container(k.m.state) }
                Label_ { x: 13; height: c.row; text: k.m.short || ""; font.pixelSize: T.small }
                Label_ { anchors.right: parent.right; height: c.row; text: k.m.state === "running" ? k.m.version || "no version" : k.m.status || ""
                    color: k.m.version ? T.text : T.dim; font.pixelSize: T.small } } }
        // not connected: nothing retries by itself
        Column { visible: !c.up; width: parent.width; spacing: 6
            Label_ { visible: !!c.h.fingerprint; width: parent.width; wrapMode: Text.Wrap; font.pixelSize: T.small; color: c.h.keyChanged ? T.state("warn") : T.dim
                text: (c.h.keyChanged ? "This name now answers with another key. Expected after a Pi was renamed or reinstalled; if not, do not trust it. " : "")
                    + "Its ed25519 key: " + (c.h.fingerprint || "") + (c.h.keyChanged ? "" : ". Trust it only if it matches the Pi.") }
            Btn { visible: !!c.h.fingerprint; text: c.h.keyChanged ? "Trust the new key" : "Trust this key"; onClicked: gcs.fleetTrust(c.h.name, c.h.fingerprint) }
            Label_ { visible: !!c.h.needsPassword; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: T.small; color: T.dim
                text: "No key of this laptop works here. Enter " + (c.h.user || "") + "'s password once to add this laptop's key." }
            Row { visible: !!c.h.needsPassword; spacing: 6
                Field { id: pw; width: c.width - 30 - give.width; echoMode: TextInput.Password; placeholderText: "Password"; onAccepted: give.clicked() }
                Btn { id: give; text: "Add key"; enabled: pw.text !== ""; onClicked: { gcs.fleetAccess(c.h.name, pw.text); pw.text = "" } } }
            Btn { visible: c.h.status !== "Connecting"; primary: true; text: "Connect"; width: parent.width; onClicked: gcs.fleetConnect(c.h.name) } }
        Label_ { visible: !!c.h.note; width: parent.width; wrapMode: Text.Wrap; font.pixelSize: T.small; color: T.state(c.h.noteState); text: c.h.note || "" }
    }
}
