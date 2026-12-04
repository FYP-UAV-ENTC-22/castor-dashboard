import QtQuick
import QtQuick.Controls.Basic
import "."
// One Pi. A click opens its own view (PiView); there the same card stands beside its components.
Rectangle {
    id: c
    property var h: ({})
    property bool open: false        // shown in the Pi's own view
    property bool again: false       // Set up once more, from the Pi's own view
    readonly property bool working: (c.h.note || "").slice(-3) === "..."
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
    // a question that opens on the card: scroll to it and put the cursor there
    Timer { id: reveal; property Item it; property Item field; interval: 80        // once the card has its new height
        function go(it, field) { reveal.it = it; reveal.field = field; restart() }
        onTriggered: {
            let f = c.parent
            while (f && f.contentY === undefined) f = f.parent
            if (f) f.contentY = Math.max(f.contentY, Math.min(f.contentHeight - f.height, it.mapToItem(f.contentItem, 0, it.height).y + 14 - f.height))
            field.forceActiveFocus()
        } }
    function labelClicked() { if (!c.open) c.picked() }
    implicitHeight: col.implicitHeight + 24
    color: !c.open && hov.hovered ? T.panelHead : T.panel; radius: 4; clip: true
    border.color: hov.hovered && !c.open ? T.lineHi : T.line
    component Note: Label_ { width: parent.width; wrapMode: Text.Wrap; font.pixelSize: T.small; color: T.state(c.h.noteState); text: c.h.note || "" }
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
            Label_ { width: parent.width - (ln.visible ? ln.width + 8 : 0); height: 15; text: (c.h.user || "") + "@" + (c.h.host || "") + (c.h.ip ? "   " + c.h.ip : ""); color: T.dim; font.pixelSize: T.small }
            Row { id: ln; visible: c.up; anchors.right: parent.right; spacing: 8
                Link { height: 15; text: "terminal"; onClicked: gcs.termOpen(c.h.name) }
                Link { height: 15; text: "desktop"; onClicked: gcs.deskOpen(c.h.name) } } }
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
        Item { visible: c.up && !c.open; width: parent.width; height: c.row        // in the Pi's own view these are buttons
            Label_ { text: "This Pi"; color: T.dim; font.pixelSize: T.small; height: c.row }
            Row { visible: !c.working; anchors.right: parent.right; spacing: 12
                ConfirmLink { height: c.row; label: "restart"; ask: "restart it?"; onConfirmed: gcs.fleetPower(c.h.name, "reboot", "") }
                ConfirmLink { height: c.row; label: "shut down"; ask: "shut it down?"; onConfirmed: gcs.fleetPower(c.h.name, "poweroff", "") } } }
        Note { visible: c.up && !!c.h.note }            // above the containers, which may not fit on the card
        // its sudo wants a password for that; the same command then also allows it from now on
        Column { id: ask; visible: c.up && !!c.h.powerAsk; width: parent.width; spacing: 6
            onVisibleChanged: if (visible) reveal.go(ask, ppw)
            Label_ { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: T.small; color: T.dim
                text: "Enter " + (c.h.user || "") + "'s password once. From then on this login may restart this Pi and shut it down without it." }
            Row { spacing: 6
                Field { id: ppw; width: c.width - 36 - pgo.width - pno.width; echoMode: TextInput.Password; placeholderText: "Password"; onAccepted: if (pgo.enabled) pgo.clicked() }
                Btn { id: pgo; text: c.h.powerAsk === "reboot" ? "Restart" : "Shut down"; enabled: ppw.text !== ""; onClicked: { gcs.fleetPower(c.h.name, c.h.powerAsk, ppw.text); ppw.text = "" } }
                Btn { id: pno; text: "×"; onClicked: { gcs.fleetPower(c.h.name, "", ""); ppw.text = "" } } } }
        // a Pi that answers but is not set up for releases (new, or the old checkout install)
        Column { id: su; visible: c.up && (!c.h.ready || c.again); width: parent.width; spacing: 6
            onVisibleChanged: if (visible && c.again) reveal.go(su, spw)
            Rectangle { width: parent.width; height: 1; color: T.line }
            Label_ { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: T.small; color: T.dim
                text: "Set up for releases (sudo, once): Docker, robot.yaml as " + (c.h.title || "") + ", folders, the boot unit, the right to restart it." }
            Row { spacing: 6
                Field { id: spw; width: c.width - 30 - sbtn.width; echoMode: TextInput.Password; placeholderText: (c.h.user || "") + "'s password"
                    onAccepted: if (sbtn.enabled) sbtn.clicked() }
                Btn { id: sbtn; text: "Set up"; enabled: spw.text !== ""; onClicked: { gcs.fleetSetup(c.h.name, spw.text, rep.on); spw.text = ""; c.again = false } } }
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
        Note { visible: !c.up && !!c.h.note }
    }
}
