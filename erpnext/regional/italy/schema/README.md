`Schema_del_file_xml_FatturaPA_v1.2.2.xsd` is the official FatturaPA schema published by the Agenzia delle Entrate
(www.fatturapa.gov.it). One change: its import of the W3C XML-Signature schema points to the small local
`xmldsig_stub.xsd`, so the test can run with no network. The stub only allows a `ds:Signature` element, which is
all the schema uses it for; the signature itself is not checked by these tests.
