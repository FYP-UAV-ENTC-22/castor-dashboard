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
            Repeater { model: ["Base station", "Base radio", "Simulator", "Voice", "Warnings", "Drones", "Program"]
                Rectangle { required property string modelData; required property int index; x: 8; width: nav.width - 16; height: 34; radius: 3; color: p.cat === index ? T.button : ma.containsMouse ? T.panel : "transparent"
                    Label_ { x: 12; height: 34; text: modelData; color: p.cat === index ? T.text : T.dim }
                    MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; onClicked: p.cat = index } } } } }
    ScrollView { id: v; anchors { left: nav.right; right: parent.right; top: parent.top; bottom: parent.bottom } contentWidth: availableWidth
        StackLayout { width: Math.min(v.availableWidth - 48, 660); x: (v.availableWidth - width) / 2; y: 20; currentIndex: p.cat
            ColumnLayout { spacing: 18; Layout.alignment: Qt.AlignTop
                Section { title: "Connection"
                    SRow { label: gcs.top.base.text || ""; last: true
                        Rectangle { width: 10; height: 10; radius: 5; anchors.verticalCenter: parent.verticalCenter; color: T.state(gcs.top.base.state) }
                        Btn { text: p.bOn ? "Disconnect" : "Connect"; primary: !p.bOn
                            tip: p.bOn ? "Stop reading corrections from the base" : "Read corrections from the base and pass them to the drones"
                            onClicked: gcs.toggle("base") } } }
                Section { title: "Server"
                    SRow { label: "Host address"; Fact { key: "base_host"; enabled: !p.bOn; tip: "The NTRIP caster or the plain TCP server the corrections come from" } }
                    SRow { label: "Server port"; last: true; Fact { key: "base_port"; enabled: !p.bOn; tip: "Its port. NTRIP casters are usually on 2101" } } }
                Section { title: "NTRIP"
                    SRow { label: "Mountpoint"; note: "Leave empty for a plain TCP server"; Fact { id: mount; key: "mountpoint"; enabled: !p.bOn; tip: "The stream of that caster, for example a base near the field" } }
                    SRow { label: "Username"; Fact { key: "username"; enabled: !p.bOn && mount.text !== ""; tip: "The login of the caster, if it asks for one" } }
                    SRow { label: "Password"; last: true; Fact { key: "password"; echoMode: show.checked ? TextInput.Normal : TextInput.Password; enabled: !p.bOn && mount.text !== ""
                            tip: "Kept in this laptop's settings file, not in the repository" }
                        Btn { id: show; checkable: true; text: checked ? "Hide" : "Show"; tip: "Show the password as text while you type it" } } }
                Item { Layout.fillHeight: true } }
            ColumnLayout { spacing: 18; Layout.alignment: Qt.AlignTop
                Section { title: "Connection"
                    SRow { label: gcs.top.radio.text || ""; last: true
                        Rectangle { width: 10; height: 10; radius: 5; anchors.verticalCenter: parent.verticalCenter; color: T.state(gcs.top.radio.state) }
                        Btn { text: p.rOn ? "Disconnect" : "Connect"; primary: !p.rOn
                            tip: p.rOn ? "Let go of the radio's serial port" : "Open the radio's serial port: telemetry in, corrections out"
                            onClicked: gcs.toggle("radio") } } }
                Section { title: "Serial"
                    SRow { label: "Serial port"; FactCombo { key: "radio_port"; model: gcs.ports; enabled: !p.rOn; tip: "Where the telemetry radio is plugged in on this laptop" }
                        Btn { text: "Refresh"; tip: "Look for serial ports again, after plugging a radio in"; onClicked: gcs.scanPorts() } }
                    SRow { label: "Baud rate"; last: true; FactCombo { key: "baud"; model: [57600, 115200].map(x => ({ text: String(x), value: x })); enabled: !p.rOn
                            tip: "Speed between this laptop and the radio, not the speed over the air. It must match the radio's own setting" } } }
                Section { title: "Sending"
                    SRow { label: "Radio limit (B/s)"; note: "Corrections are held to this rate. Bench limit was about 1150."; Fact { key: "wire_limit"
                            tip: "Corrections above this rate are dropped, so telemetry still gets through" } }
                    SRow { label: "Send ground station heartbeat"; last: true; FactToggle { key: "heartbeat"
                            tip: "Tell the drones a ground station is listening. Some failsafes count on hearing it" } } }
                Item { Layout.fillHeight: true } }
            // The simulator stands in for all three links at once, over TCP, so it may run on
            // another computer. What serves them is castor-main's stack_sim/ground_link.py.
            ColumnLayout { spacing: 18; Layout.alignment: Qt.AlignTop
                Section { title: "Connect to"
                    SRow { label: "Where the drones come from"; last: true
                        note: gcs.top.anyOn ? "Disconnect first to change this" : "Chosen in the top bar too, beside Connect"
                        FactCombo { key: "source"; enabled: gcs.top.anyOn !== true; implicitWidth: 250
                            model: [{ text: "Real hardware", value: "real" }, { text: "Simulator", value: "sim" }]
                            tip: "Real: the radio and the LoRa receiver on this laptop's USB. Simulator: all three links over TCP" } } }
                Section { title: "Where the simulator runs"
                    SRow { label: "Address"; note: "127.0.0.1 when it runs on this computer"
                        Fact { key: "sim_host"; enabled: gcs.top.anyOn !== true
                            tip: "The computer running stack_sim's ground_link.py, by name or address" } }
                    SRow { label: "Base radio port"; Fact { key: "sim_radio_port"; implicitWidth: 100
                            tip: "Where the mock base radio serves MAVLink. ground_link.py's --radio-port" } }
                    SRow { label: "LoRa receiver port"; Fact { key: "sim_lora_port"; implicitWidth: 100
                            tip: "Where the mock ground LoRa receiver serves its lines. ground_link.py's --lora-port" } }
                    SRow { label: "Corrections port"; last: true; Fact { key: "sim_base_port"; implicitWidth: 100
                            tip: "Where the mock base station serves RTCM. ground_link.py's --rtcm-port" } } }
                Label_ { Layout.fillWidth: true; wrapMode: Text.WordWrap; color: T.dim; font.pixelSize: T.small
                    text: "Real and Simulator are never both connected: every drone's state would come from two places at once and nothing in the window could tell them apart.\n\nStart the simulator, its stacks and ground_link.py first, then press Connect here. Wi-Fi is not part of that button, and the simulator is reached over the network, so bring Wi-Fi up first with its own button in the top bar." }
                Item { Layout.fillHeight: true } }
            ColumnLayout { spacing: 18; Layout.alignment: Qt.AlignTop
                Section { title: "Voice"
                    SRow { label: "Speak"; FactCombo { key: "voice_level"; model: [{ text: "Nothing", value: 0 }, { text: "Critical only", value: 1 }, { text: "Important", value: 2 }, { text: "Everything", value: 3 }]
                            tip: "How much is said out loud. What belongs to each level is written below" } }
                    SRow { label: "Volume"
                        Slider { id: vol; width: 220; from: 10; to: 100; stepSize: 5; value: gcs.conf.voice_volume
                            ToolTip.visible: hovered; ToolTip.delay: T.tipWait; ToolTip.text: "How loud the callouts are spoken: " + Math.round(value) + " of 100"
                            onPressedChanged: if (!pressed) { gcs.saveCfg({ voice_volume: Math.round(value) }); value = Qt.binding(() => gcs.conf.voice_volume) } } }
                    SRow { label: "Test"; last: true; Btn { text: "Play"; tip: "Say one line, to hear the volume and that the speakers work"; onClicked: gcs.testVoice() } } }
                Label_ { Layout.fillWidth: true; wrapMode: Text.WordWrap; color: T.dim; font.pixelSize: T.small
                    text: "Critical: link lost, battery critical, failsafe, corrections stopped.\nImportant: also RTK changes, armed, disarmed, connected.\nEverything: also flight mode changes.\n\nThe same event on several drones is spoken once. Short RTK changes, repeats and old news are left out. Drone text messages are shown but not spoken." }
                Item { Layout.fillHeight: true } }
            ColumnLayout { spacing: 18; Layout.alignment: Qt.AlignTop
                Section { title: "Battery"
                    SRow { label: "Low (V)"; Fact { key: "batt_warn"; implicitWidth: 100; tip: "Under this the battery turns orange and is called out" } }
                    SRow { label: "Critical (V)"; last: true; Fact { key: "batt_crit"; implicitWidth: 100; tip: "Under this it turns red and is called out as critical" } } }
                Section { title: "Link"
                    SRow { label: "Old data after (s)"; Fact { key: "link_warn"; implicitWidth: 100; tip: "No telemetry from a drone for this long: its card turns orange" } }
                    SRow { label: "Link lost after (s)"; Fact { key: "link_lost"; implicitWidth: 100; tip: "No telemetry for this long: the link counts as lost, which is called out" } }
                    SRow { label: "Corrections stopped after (s)"; last: true; Fact { key: "rtcm_warn"; implicitWidth: 100; tip: "Nothing from the base for this long: the corrections count as stopped" } } }
                Item { Layout.fillHeight: true } }
            ColumnLayout { spacing: 18; Layout.alignment: Qt.AlignTop
                Section { title: "Names"
                    // One row per card: the setup's drones and its payload FC (team.py), named by MAVLink ID
                    Repeater { model: gcs.drones; SRow { required property int index; required property var modelData
                        label: "ID " + modelData.sysid + (modelData.sysid === gcs.lineupInfo.payload ? " (payload)" : ""); last: index === gcs.drones.length - 1
                        Fact { key: "names"; index: parent.parent.modelData.sysid - 1; tip: "What the drone with this MAVLink ID is called everywhere in the dashboard" } } } }
                Section { title: "Team"
                    SRow { label: "From"; last: true; note: gcs.lineupInfo.problems.length ? "Skipped: " + gcs.lineupInfo.problems.join("; ") : ""
                        Text { text: gcs.lineupInfo.text; color: T.text; wrapMode: Text.Wrap; width: Math.min(implicitWidth, 260)
                            ToolTip.visible: tm.containsMouse; ToolTip.delay: T.tipWait
                            ToolTip.text: "The cards follow the castor-main setup: the checkout this dashboard runs in, else the newest release made on this laptop. Read at start"
                            MouseArea { id: tm; anchors.fill: parent; hoverEnabled: true } } } }
                Item { Layout.fillHeight: true } }
            ColumnLayout { spacing: 18; Layout.alignment: Qt.AlignTop
                Section { title: "Program"
                    SRow { label: "Connect at start"; note: "Reconnects by itself after a drop, until you press Disconnect"
                        FactToggle { key: "autoconnect"; tip: "Open the base station, the radio and the LoRa receiver as soon as the dashboard starts" } }
                    SRow { label: "Join " + gcs.wifiName + " at start"; note: "Only onto a Wi-Fi interface that has no address, so it never takes over the network this program is reached on"
                        FactToggle { key: "wifi_connect"; tip: "Bring the two networks chosen in the top bar's Wi-Fi dropdowns up when the dashboard starts" } }
                    SRow { label: "Log folder"; note: gcs.top.session || gcs.conf.log_dir; last: true } } 
                Section { title: "QGroundControl (its page here, or another one on this computer)"
                    SRow { label: "Copy telemetry to UDP"; note: gcs.conf.mirror ? gcs.top.qgc || "" : "Also for MAVProxy, which only listens"
                        FactToggle { key: "mirror"; tip: "Send a copy of every drone's telemetry to a UDP port on this computer. Without it the QGC page gets nothing" } }
                    SRow { label: "UDP port"; Fact { key: "mirror_port"; implicitWidth: 100; tip: "The port the copy goes to. QGroundControl listens on 14550 by itself" } }
                    SRow { label: "It may send to the drones"
                        FactCombo { key: "qgc"; enabled: gcs.conf.mirror === true; model: gcs.qgcMay; implicitWidth: 250
                            tip: "What is let through from QGroundControl to the drones. Arming, flight modes, take-off, mission changes and motor tests never are" } }
                    SRow { label: "Parameters loaded"; note: gcs.top.params || "None yet. They are loaded when QGroundControl asks."; last: true } }
                Label_ { Layout.fillWidth: true; wrapMode: Text.WordWrap; color: T.dim; font.pixelSize: T.small
                    text: "Questions: it can show the parameters and missions of every drone.\nParameters: it can also change them, on a drone that is disarmed.\nCalibration and restart: also the sensors' and the remote control's calibration and a restart of the flight controller, on a drone that is disarmed.\nArming, flight modes, take-off, mission changes and motor tests are never passed on, and it is told so.\n\nAll drones share the base radio and corrections go first, so the first load of the parameters takes minutes. They are kept on this computer and only checked after that." }
                Item { Layout.fillHeight: true } } } }
}
