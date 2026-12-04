import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import "."
Item {
    id: p
    property int cat: 0
    readonly property bool bOn: gcs.top.base.on === true
    readonly property bool rOn: gcs.top.radio.on === true
    Rectangle { id: nav; width: 190; height: parent.height; color: T.toolbar
        Column { y: 10; width: parent.width
            Repeater { model: ["Base station", "Base radio", "Voice", "Warnings", "Drones", "Program"]
                Rectangle { required property string modelData; required property int index; x: 8; width: nav.width - 16; height: 34; radius: 3; color: p.cat === index ? T.button : ma.containsMouse ? T.panel : "transparent"
                    Label_ { x: 12; height: 34; text: modelData; color: p.cat === index ? T.text : T.dim }
                    MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; onClicked: p.cat = index } } } } }
    ScrollView { id: v; anchors { left: nav.right; right: parent.right; top: parent.top; bottom: parent.bottom } contentWidth: availableWidth
        StackLayout { width: Math.min(v.availableWidth - 48, 660); x: (v.availableWidth - width) / 2; y: 20; currentIndex: p.cat
            ColumnLayout { spacing: 18; Layout.alignment: Qt.AlignTop
                Section { title: "Connection"
                    SRow { label: gcs.top.base.text || ""; last: true
                        Rectangle { width: 10; height: 10; radius: 5; anchors.verticalCenter: parent.verticalCenter; color: T.state(gcs.top.base.state) }
                        Btn { text: p.bOn ? "Disconnect" : "Connect"; primary: !p.bOn; onClicked: gcs.toggle("base") } } }
                Section { title: "Server"
                    SRow { label: "Host address"; Fact { key: "base_host"; enabled: !p.bOn } }
                    SRow { label: "Server port"; last: true; Fact { key: "base_port"; enabled: !p.bOn } } }
                Section { title: "NTRIP"
                    SRow { label: "Mountpoint"; note: "Leave empty for a plain TCP server"; Fact { id: mount; key: "mountpoint"; enabled: !p.bOn } }
                    SRow { label: "Username"; Fact { key: "username"; enabled: !p.bOn && mount.text !== "" } }
                    SRow { label: "Password"; last: true; Fact { key: "password"; echoMode: show.checked ? TextInput.Normal : TextInput.Password; enabled: !p.bOn && mount.text !== "" } Btn { id: show; checkable: true; text: checked ? "Hide" : "Show" } } } 
                Item { Layout.fillHeight: true } }
            ColumnLayout { spacing: 18; Layout.alignment: Qt.AlignTop
                Section { title: "Connection"
                    SRow { label: gcs.top.radio.text || ""; last: true
                        Rectangle { width: 10; height: 10; radius: 5; anchors.verticalCenter: parent.verticalCenter; color: T.state(gcs.top.radio.state) }
                        Btn { text: p.rOn ? "Disconnect" : "Connect"; primary: !p.rOn; onClicked: gcs.toggle("radio") } } }
                Section { title: "Serial"
                    SRow { label: "Serial port"; FactCombo { key: "radio_port"; model: gcs.ports; enabled: !p.rOn } Btn { text: "Refresh"; onClicked: gcs.scanPorts() } }
                    SRow { label: "Baud rate"; last: true; FactCombo { key: "baud"; model: [57600, 115200].map(x => ({ text: String(x), value: x })); enabled: !p.rOn } } }
                Section { title: "Sending"
                    SRow { label: "Radio limit (B/s)"; note: "Corrections are held to this rate. Bench limit was about 1150."; Fact { key: "wire_limit" } }
                    SRow { label: "Send ground station heartbeat"; last: true; FactToggle { key: "heartbeat" } } } 
                Item { Layout.fillHeight: true } }
            ColumnLayout { spacing: 18; Layout.alignment: Qt.AlignTop
                Section { title: "Voice"
                    SRow { label: "Speak"; FactCombo { key: "voice_level"; model: [{ text: "Nothing", value: 0 }, { text: "Critical only", value: 1 }, { text: "Important", value: 2 }, { text: "Everything", value: 3 }] } }
                    SRow { label: "Volume"
                        Slider { id: vol; width: 220; from: 10; to: 100; stepSize: 5; value: gcs.conf.voice_volume; onPressedChanged: if (!pressed) { gcs.saveCfg({ voice_volume: Math.round(value) }); value = Qt.binding(() => gcs.conf.voice_volume) } } }
                    SRow { label: "Test"; last: true; Btn { text: "Play"; onClicked: gcs.testVoice() } } }
                Label_ { Layout.fillWidth: true; wrapMode: Text.WordWrap; color: T.dim; font.pixelSize: T.small
                    text: "Critical: link lost, battery critical, failsafe, corrections stopped.\nImportant: also RTK changes, armed, disarmed, connected.\nEverything: also flight mode changes.\n\nThe same event on several drones is spoken once. Short RTK changes, repeats and old news are left out. Drone text messages are shown but not spoken." }
                Item { Layout.fillHeight: true } }
            ColumnLayout { spacing: 18; Layout.alignment: Qt.AlignTop
                Section { title: "Battery"
                    SRow { label: "Low (V)"; Fact { key: "batt_warn"; implicitWidth: 100 } }
                    SRow { label: "Critical (V)"; last: true; Fact { key: "batt_crit"; implicitWidth: 100 } } }
                Section { title: "Link"
                    SRow { label: "Old data after (s)"; Fact { key: "link_warn"; implicitWidth: 100 } }
                    SRow { label: "Link lost after (s)"; Fact { key: "link_lost"; implicitWidth: 100 } }
                    SRow { label: "Corrections stopped after (s)"; last: true; Fact { key: "rtcm_warn"; implicitWidth: 100 } } } 
                Item { Layout.fillHeight: true } }
            ColumnLayout { spacing: 18; Layout.alignment: Qt.AlignTop
                Section { title: "Names"
                    Repeater { model: 4; SRow { required property int index; label: "ID " + (index + 1); last: index === 3; Fact { key: "names"; index: parent.parent.index } } } } 
                Item { Layout.fillHeight: true } }
            ColumnLayout { spacing: 18; Layout.alignment: Qt.AlignTop
                Section { title: "Program"
                    SRow { label: "Connect at start"; note: "Reconnects by itself after a drop, until you press Disconnect"; FactToggle { key: "autoconnect" } }
                    SRow { label: "Log folder"; note: gcs.top.session || gcs.conf.log_dir; last: true } } 
                Section { title: "QGroundControl (its page here, or another one on this computer)"
                    SRow { label: "Copy telemetry to UDP"; note: gcs.conf.mirror ? gcs.top.qgc || "" : "Also for MAVProxy, which only listens"; FactToggle { key: "mirror" } }
                    SRow { label: "UDP port"; Fact { key: "mirror_port"; implicitWidth: 100 } }
                    SRow { label: "It may send to the drones"
                        FactCombo { key: "qgc"; enabled: gcs.conf.mirror === true; model: gcs.qgcMay; implicitWidth: 250 } }
                    SRow { label: "Parameters loaded"; note: gcs.top.params || "None yet. They are loaded when QGroundControl asks."; last: true } }
                Label_ { Layout.fillWidth: true; wrapMode: Text.WordWrap; color: T.dim; font.pixelSize: T.small
                    text: "Questions: it can show the parameters and missions of every drone.\nParameters: it can also change them, on a drone that is disarmed.\nCalibration and restart: also the sensors' and the remote control's calibration and a restart of the flight controller, on a drone that is disarmed.\nArming, flight modes, take-off, mission changes and motor tests are never passed on, and it is told so.\n\nAll drones share the base radio and corrections go first, so the first load of the parameters takes minutes. They are kept on this computer and only checked after that." }
                Item { Layout.fillHeight: true } } } }
}
