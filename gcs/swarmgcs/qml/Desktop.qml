import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import Castor 1.0
import "."
// The desktop of one Pi over SSH (vnc.py). Nothing is asked of the Pi while this page is not shown.
Item {
    id: p
    readonly property var d: gcs.desk
    readonly property bool on: p.d.state === "on"
    onVisibleChanged: { p.d.watch(visible); if (visible && p.on) view.forceActiveFocus() }
    ColumnLayout { anchors { fill: parent; margins: 8 } spacing: 8
        RowLayout { Layout.fillWidth: true; Layout.maximumHeight: T.control; spacing: 8
            Row { Layout.preferredHeight: T.control; spacing: 2
                Repeater { model: gcs.fleet.length
                    Chip { required property int index; readonly property var h: gcs.fleet[index] || ({}); y: 2; text: h.title || ""; on: p.d.name === h.name
                        tip: "Show this Pi's desktop. The one shown now is closed: they share one Wi-Fi"; onClicked: gcs.deskOpen(h.name) } } }
            Label_ { visible: p.on; text: p.d.info; color: T.dim; font.pixelSize: T.small }
            Label_ { Layout.fillWidth: true; visible: p.on && gcs.deskCalm; text: "A drone is armed: held to 1 Mbit/s"; color: T.state("warn"); font.pixelSize: T.small }
            Item { Layout.fillWidth: true; visible: !(p.on && gcs.deskCalm) }
            Chip { y: 0; visible: p.on; text: p.d.lookOnly ? "Looking only" : "Mouse and keys: yes"; on: !p.d.lookOnly
                tip: p.d.lookOnly ? "Let the mouse and the keyboard through to the Pi again" : "Only watch: the mouse and the keyboard do not reach the Pi"
                onClicked: p.d.lookOnly = !p.d.lookOnly }
            Label_ { visible: p.on; text: "At most"; color: T.dim }
            Combo { id: lim; visible: p.on; implicitWidth: 110; model: p.d.limits.map(x => ({ text: x ? x + " Mbit/s" : "No limit", value: x }))
                tip: "What the desktop may take of the Wi-Fi the drones use. It is held lower by itself while a drone is armed"
                Component.onCompleted: currentIndex = Math.max(0, model.findIndex(x => x.value === p.d.limit)); onActivated: p.d.limit = currentValue }
            Combo { visible: p.on; implicitWidth: 150; model: [{ text: "Exact (text)", value: false }, { text: "JPEG (video)", value: true }]
                tip: "Exact: every pixel as it is, best for reading text. JPEG: smaller and faster, better for anything that moves"
                Component.onCompleted: currentIndex = p.d.photo ? 1 : 0; onActivated: p.d.photo = currentValue }
            Btn { visible: p.d.state !== "off"; text: "Close"; tip: "Close the desktop and let the Pi stop its VNC server"; onClicked: p.d.close() } }
        Rectangle { Layout.fillWidth: true; Layout.fillHeight: true; color: T.toolbar; radius: 3; border.color: view.activeFocus ? T.primary : T.line; clip: true
            DesktopView { id: view; anchors { fill: parent; margins: 1 } desktop: p.d; visible: p.on; focus: true
                Image { source: view.picture; x: view.area.x; y: view.area.y; width: view.area.width; height: view.area.height; cache: false; smooth: width !== sourceSize.width } }
            Column { visible: !p.on; anchors.centerIn: parent; spacing: 12; width: Math.min(parent.width - 40, 560)
                Label_ { width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; font.pixelSize: T.head; color: p.d.state === "bad" ? T.state("bad") : T.text
                    text: p.d.state === "off" ? "Choose a Pi to see its desktop" : p.d.title + ": " + p.d.text }
                Btn { anchors.horizontalCenter: parent.horizontalCenter; visible: p.d.state === "bad"; text: "Try again"; onClicked: p.d.again() }
                Label_ { width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; color: T.faint; font.pixelSize: T.small
                    text: "It comes over SSH with this laptop's key; the Pi opens no port for it. It shares the Wi-Fi with the drones, so it keeps to a limit and stops while this page is not shown." } } } }
    Connections { target: p.d; function onChanged() { if (p.on && p.visible && !view.activeFocus && !p.was) view.forceActiveFocus(); p.was = p.on } }
    property bool was: false
}
