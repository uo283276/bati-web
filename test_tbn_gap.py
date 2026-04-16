import json

tSeq = "WEGPEHACDLSN---FVILPDLCFFL"
qSeq = "WTGSQLACWTNSETPWSYFPKISIYL"
# Actually from image:
tSeq = "WEGPEHACDLSN---FVIL"
qSeq = "W G + AC ++   + P + +L" # Wait, query seq is "WTGSQLACWTNSETPWSYF"
qSeq = "WTGSQLACWTNSETPWSYF"

# Find gaps
for c in range(len(tSeq)):
    if tSeq[c] == '-':
        print(f"Gap at {c}: Query has {qSeq[c]}")
# Should print E, T, P

