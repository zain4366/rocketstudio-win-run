"""An example receiver in C++ for the format as it is set (ADR-035 decision 17): the Format tab shows it, and the checks compile it and read a stream with it."""

from __future__ import annotations

from . import text
from .settings import COLUMNS, SEPARATORS, BenchInputs, Text


def _c(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t") + '"'


CHECKS = {
    "xor": '''// The bytes before the '*', without a '$' at the start, XORed: two hexadecimal digits.
static bool benchCheck(const char *s, const char *star) {
  unsigned c = 0;
  for (s += *s == '$'; s < star; s++) c ^= (unsigned char)*s;
  return strlen(star) == 3 && strtoul(star + 1, 0, 16) == c;
}
''',
    "crc16": '''// CRC-16/CCITT-FALSE over the bytes before the '*', without a '$' at the start: four hexadecimal digits.
static bool benchCheck(const char *s, const char *star) {
  unsigned c = 0xFFFF;
  for (s += *s == '$'; s < star; s++) {
    c ^= (unsigned)(unsigned char)*s << 8;
    for (int i = 0; i < 8; i++) c = (c & 0x8000 ? (c << 1) ^ 0x1021 : c << 1) & 0xFFFF;
  }
  return strlen(star) == 5 && strtoul(star + 1, 0, 16) == c;
}
'''}


def text_receiver(fmt: Text, baud: int, rule_text: str = "EVENT DROGUE") -> str:
    ids = text.names(fmt)
    width = max(map(len, ids))
    fields = "\n".join(f"  double {i};{' ' * (width - len(i))}  // {COLUMNS[c.key][0].lower()}" + (f", {c.unit}" if c.unit != "1" else "") for i, c in zip(ids, fmt.columns))
    reads = " &&\n         ".join(f"benchCell(&p, &out->{i})" for i in ids)
    check = CHECKS.get(fmt.check, "")
    size = max(160, 24 + sum(16 + c.digits for c in fmt.columns))
    first = [f'  const size_t n = strlen({_c(fmt.prefix)});', f"  if (strncmp(line, {_c(fmt.prefix)}, n) != 0 || line[n] != '{'\\t' if fmt.separator == 'tab' else SEPARATORS[fmt.separator]}') return false;", "  const char *p = line + n + 1;"] if fmt.prefix else ["  const char *p = line;"]
    star = ["  const char *star = strrchr(line, '*');", "  if (!star || !benchCheck(line, star)) return false;"] if check else []
    use = next((i for i in ids if i.startswith("accel_z")), ids[0])
    return f'''// One line of the test bench's stream -> one BenchLine. Made for the format as it is set now; make it again after a change.
// Standard C++, and a sketch for Arduino boards. On an 8-bit board a double holds about 7 digits, too few for a latitude or longitude.
#include <stdlib.h>
#include <string.h>

struct BenchLine {{
{fields}
}};

{check + chr(10) if check else ""}// The next cell into its field; an empty cell (nothing new from that sensor) leaves the field as it was. False when the line has no more cells or this one is no number.
static bool benchCell(const char **p, double *field) {{
  if (!*p) return false;
  const char *s = *p;
  size_t n = strcspn(s, {_c(SEPARATORS[fmt.separator] + "*")});
  char cell[32], *end;
  if (n >= sizeof cell) return false;
  memcpy(cell, s, n);
  cell[n] = 0;
  *p = s[n] == {_c(SEPARATORS[fmt.separator]).replace('"', "'")} ? s + n + 1 : 0;
  if (!n || strcmp(cell, "nan") == 0) return true;
  double v = strtod(cell, &end);
  if (*end) return false;
  *field = v;
  return true;
}}

// False for a line that is not one of the bench's, or a broken one: wait for the next.
bool benchRead(char *line, BenchLine *out) {{
  line[strcspn(line, "\\r\\n")] = 0;
{chr(10).join([*star, *first])}
  return {reads} &&
         !p;                                      // nothing may follow
}}

#ifdef ARDUINO
BenchLine now;
char line[{size}];
size_t used = 0;

void setup() {{ Serial.begin({baud}); }}

void loop() {{
  while (Serial.available()) {{
    char c = Serial.read();
    if (c != '\\n') {{
      if (used < sizeof line - 1) line[used++] = c;
      continue;
    }}
    line[used] = 0;
    used = 0;
    if (!benchRead(line, &now)) continue;
    // Give the readings to your flight code in the place of the sensors' own:
    //   flight.update(now.{use});
    // and where it fires an output, say so, so that the bench can put it on the timeline:
    //   Serial.println("{rule_text}");
  }}
}}
#endif
'''


def mavlink_receiver(baud: int) -> str:
    return f'''// The bench's MAVLink stream, read with the MAVLink project's own C headers (common dialect). A PX4 board needs none of this: it reads
// HIL_SENSOR and HIL_GPS by itself once it is set up for hardware-in-the-loop.
#include "mavlink/common/mavlink.h"

#ifdef ARDUINO
void setup() {{ Serial.begin({baud}); }}

void loop() {{
  static mavlink_message_t msg;
  static mavlink_status_t status;
  while (Serial.available()) {{
    if (!mavlink_parse_char(MAVLINK_COMM_0, Serial.read(), &msg, &status)) continue;
    if (msg.msgid == MAVLINK_MSG_ID_HIL_SENSOR) {{
      mavlink_hil_sensor_t s;
      mavlink_msg_hil_sensor_decode(&msg, &s);
      // s.xacc points to the nose, m/s2; s.abs_pressure in hPa; s.fields_updated says what is new
    }} else if (msg.msgid == MAVLINK_MSG_ID_HIL_GPS) {{
      mavlink_hil_gps_t g;
      mavlink_msg_hil_gps_decode(&msg, &g);
      // g.lat and g.lon in 1e-7 deg, g.alt in mm above sea level
    }}
  }}
}}
#endif
'''


def receiver(inp: BenchInputs, rule_text: str = "EVENT DROGUE") -> str:
    return mavlink_receiver(inp.serial.baud) if inp.format == "mavlink" else text_receiver(inp.text, inp.serial.baud, rule_text)
