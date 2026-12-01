import QtQuick
import "."
Toggle { property string key; checked: gcs.conf[key] === true; onToggled: { gcs.saveCfg({ [key]: checked }); checked = Qt.binding(() => gcs.conf[key] === true) } }
