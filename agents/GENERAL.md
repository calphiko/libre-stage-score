# Generelles

- Die Projektsprache ist deutsch
- Die Projektstruktur ist in der Datei `project_structure.md` dokumentiert
- Das Dokumentationsverzeichnis ist docs/


# TechStack

- Das Backend ist in Python geschrieben.
- Das Backend ist eine FastAPI-Anwendung.
- Die App ist als verteilte app realisiert. D.H. es gibt hubs und spokes. Die genauer realisierung ist in docs/PLAN_DISTRIBUTED_SYNC.md dokumentiert
- Das Frontend ist in Svelte realisiert. Eventuelle berechnungen dürfen in Rust-WASM-Modulen durchgeführt werden. Die Kommunikation zwischen Frontend und Backend erfolgt über REST-API und Websockets. Die API soll in docs/API.md dokumentiert sein.

# Testing Pull Requests

## Backend
- Aktuell wird alles im main branch entwickelt. Ziel nach dem ersten Release ist es, die Entwicklung in Feature Branches zu organisieren. Auf den Main soll dann nicht mehr direkt gepusht werden können. Vor dem Merge muss sichergestellt werden, dass es eine Testchain für den zusätzlichen Code gibt. Die Testabdeckung (Coverage) muss mindestens 80% betragen.
- Es ist immer darauf zu achten, dass jeder Endpoint die Rollenberechtigungen entsprechend der Vorgabe selbst abprüft. Die Rollenberechtigungen sind in der Datei `docs/ROLES.md` dokumentiert.

## Frontend
- Aktuell wird alles im Main Branch entwickelt. Ziel nach dem ersten Release ist es, die Entwicklung in Feature Branches zu organisieren. Auf den Main soll dann nicht mehr direkt gepusht werden können. 

