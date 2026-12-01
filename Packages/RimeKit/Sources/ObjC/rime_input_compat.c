/* Portable production implementation; built by the RimeKitObjC target.
 * Only calls the versioned official table, never deprecated RimeSetInput.
 */
#include "../C/rime_input_compat.h"
#include <stdlib.h>
#include <string.h>

/* Upstream's HAS_MEMBER tests only the start of a member. Require its entire
 * function pointer to fit, and reject negative sizes before any tail access.
 */
static Bool has_bytes(const RimeApi* api, size_t offset, size_t width) {
  if (!api || api->data_size < 0)
    return False;
  size_t bytes = sizeof(api->data_size) + (size_t)api->data_size;
  return offset <= bytes && width <= bytes - offset;
}
#define HAS_FUNCTION(api, name) \
  (has_bytes((api), offsetof(RimeApi, name), sizeof((api)->name)) && (api)->name)

Bool MinisRimeInputContractEnabled(void) {
  return MINIS_RIME_REPLACE_CONTRACT == 1;
}

Bool MinisRimeInputAPIAvailable(const RimeApi* api) {
  /* Check the known common-prefix version slot BEFORE the ambiguous tail.
   * The string is a runtime guard, not a substitute for binary provenance.
   * 1.8.5/old T9 forks must fail before a wrong-ABI tail could be called.
   */
  if (!HAS_FUNCTION(api, get_version))
    return False;
  const char* version = api->get_version();
  if (!version || strcmp(version, MINIS_RIME_INPUT_VERSION) != 0)
    return False;
  return HAS_FUNCTION(api, find_session) && HAS_FUNCTION(api, get_input) &&
         HAS_FUNCTION(api, get_caret_pos) && HAS_FUNCTION(api, set_input);
}

static Bool valid_utf8(const char* text, size_t size) {
  if (!text)
    return size == 0;
  const unsigned char* s = (const unsigned char*)text;
  size_t i = 0;
  while (i < size) {
    unsigned char c = s[i++];
    if (c == 0) /* C set_input cannot represent an embedded NUL. */
      return False;
    if (c < 0x80)
      continue;
    size_t trailing;
    unsigned char lo = 0x80, hi = 0xbf;
    if (c >= 0xc2 && c <= 0xdf) {
      trailing = 1;
    } else if (c >= 0xe0 && c <= 0xef) {
      trailing = 2;
      if (c == 0xe0) lo = 0xa0; /* no overlong encoding */
      if (c == 0xed) hi = 0x9f; /* no UTF-16 surrogates */
    } else if (c >= 0xf0 && c <= 0xf4) {
      trailing = 3;
      if (c == 0xf0) lo = 0x90;
      if (c == 0xf4) hi = 0x8f; /* <= U+10FFFF */
    } else {
      return False;
    }
    if (trailing > size - i || s[i] < lo || s[i] > hi)
      return False;
    ++i;
    while (--trailing) {
      if (s[i] < 0x80 || s[i] > 0xbf)
        return False;
      ++i;
    }
  }
  return True;
}

static Bool boundary(const char* input, size_t length, size_t pos) {
  return pos == length || (((unsigned char)input[pos] & 0xc0) != 0x80);
}

MinisRimeInputResult MinisRimeReplaceInputChecked(
    const RimeApi* api, RimeSessionId session, size_t pos, size_t count,
    RimeStringSlice replacement) {
  if (!MinisRimeInputContractEnabled())
    return MinisRimeInputBlockedContract;
  if (!replacement.str && replacement.length)
    return MinisRimeInputInvalidArgument;
  if (!MinisRimeInputAPIAvailable(api))
    return MinisRimeInputUnsupportedAPI;
  if (!session || !api->find_session(session))
    return MinisRimeInputInvalidSession;
  const char* input = api->get_input(session);
  if (!input)
    return MinisRimeInputInvalidSession;
  size_t length = strlen(input);
  if (pos > length || count > length - pos)
    return MinisRimeInputInvalidRange;
  size_t retained = length - count;
  if (replacement.length > SIZE_MAX - retained ||
      retained + replacement.length == SIZE_MAX)
    return MinisRimeInputInvalidRange;
  if (!valid_utf8(input, length) ||
      !valid_utf8(replacement.str, replacement.length))
    return MinisRimeInputInvalidUTF8;
  size_t caret = api->get_caret_pos(session);
  if (!boundary(input, length, pos) ||
      !boundary(input, length, pos + count) || caret > length ||
      !boundary(input, length, caret))
    return MinisRimeInputInvalidRange;

  /* Copy the whole new buffer before mutating: both input and replacement
   * may alias engine-owned memory invalidated by set_input. All failures up
   * to this point (and allocation failure) leave input/caret/composition alone.
   */
  size_t new_length = retained + replacement.length;
  char* next = (char*)malloc(new_length + 1);
  if (!next)
    return MinisRimeInputNoMemory;
  memcpy(next, input, pos);
  if (replacement.length)
    memcpy(next + pos, replacement.str, replacement.length);
  memcpy(next + pos + replacement.length, input + pos + count,
         length - pos - count);
  next[new_length] = '\0';

  /* Application v1 deliberately ends caret at the entire raw input's end.
   * Pinned Context::set_input does exactly one update/Compose itself. Do not
   * call set_caret_pos: it would cause another update and guess old semantics.
   * Pinned RimeSetInput returns False ONLY before mutation (no session/context).
   * No speculative rollback: it cannot restore candidates/commit history.
   */
  Bool accepted = api->set_input(session, next);
  free(next);
  return accepted ? MinisRimeInputOK : MinisRimeInputEngineRejected;
}

Bool MinisRimeReplaceInputSlice(RimeSessionId session, size_t pos, size_t count,
                                RimeStringSlice replacement) {
  if (!MinisRimeInputContractEnabled())
    return False; /* do not even access an engine in blocked builds */
  return MinisRimeReplaceInputChecked(rime_get_api(), session, pos, count,
                                     replacement) == MinisRimeInputOK;
}

Bool RimeReplaceInput(RimeSessionId session, size_t pos, size_t count,
                      const char* replacement) {
  if (!replacement)
    return False;
  RimeStringSlice slice = {replacement, strlen(replacement)};
  return MinisRimeReplaceInputSlice(session, pos, count, slice);
}

const MinisRimeInputApi* minis_rime_input_get_api(void) {
  static const MinisRimeInputApi api = {
      sizeof(MinisRimeInputApi) - sizeof(int), MINIS_RIME_REPLACE_CONTRACT,
      &RimeReplaceInput};
  return &api;
}
