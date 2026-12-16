import QtQuick

// 7.18.1: quante cifre dopo il punto a video (Monitor e mappa di decodifica). "auto" o da 0
// a 6; accanto a ogni scelta un esempio. Copia valore e CSV hanno sempre tutte le cifre.
AppCombo {
    label: qsTr("Decimali")
    fieldWidth: 86          // con meno, nel carattere a spaziatura fissa "auto" diventa "aut"
    mono: true
    popupWidth: 250
    model: backend.decimalChoices
    labels: [qsTr("auto"), "0", "1", "2", "3", "4", "5", "6"]
    details: [qsTr("2 decimali, 3 cifre sotto 1"), "232", "231.9", "231.89", "231.890", "231.8902",
              "231.89015", "231.890152"]
}
