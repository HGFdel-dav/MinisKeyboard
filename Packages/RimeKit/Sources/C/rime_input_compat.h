/* Local input compatibility contract, independent of the upstream RimeApi.
 * Copyright 2026 MinisKeyboard contributors. Distributed under BSD-3-Clause.
 */
#ifndef MINIS_RIME_INPUT_COMPAT_H_
#define MINIS_RIME_INPUT_COMPAT_H_
#include "rime_api.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Application contract v1 is enabled by default: strict raw UTF-8 byte
 * ranges, preserved prefix/suffix, caret at the whole new input's end. This
 * matches T9 refinement/reversal followed by ordinary end-appending input.
 * Historical RimeReplaceInput binary-behavior equivalence is NOT claimed.
 * An explicit =0 build remains available for fail-closed diagnostic testing.
 */
#ifndef MINIS_RIME_REPLACE_CONTRACT
#define MINIS_RIME_REPLACE_CONTRACT 1
#endif
#if MINIS_RIME_REPLACE_CONTRACT != 0 && MINIS_RIME_REPLACE_CONTRACT != 1
#error "MINIS_RIME_REPLACE_CONTRACT must be 0 (disabled) or 1 (application v1)"
#endif
#define MINIS_RIME_INPUT_VERSION "1.18.0"
#define MINIS_RIME_INPUT_REVISION "492eec0fb6201fa0cf07fe0efd817398392525aa"

typedef enum {
  MinisRimeInputOK = 0,
  MinisRimeInputBlockedContract,
  MinisRimeInputUnsupportedAPI,
  MinisRimeInputInvalidArgument,
  MinisRimeInputInvalidSession,
  MinisRimeInputInvalidUTF8,
  MinisRimeInputInvalidRange,
  MinisRimeInputNoMemory,
  MinisRimeInputEngineRejected
} MinisRimeInputResult;

/* Explicit length prevents NSString's embedded U+0000 being silently truncated.
 * This API never creates sessions, commits, clears composition, simulates keys,
 * clamps ranges, restores a guessed caret or restores guessed selected segments.
 * Call on the same serialized owner as other Rime operations (no new queue).
 */
RIME_API Bool MinisRimeInputContractEnabled(void);
RIME_API Bool MinisRimeInputAPIAvailable(const RimeApi* api);
RIME_API MinisRimeInputResult MinisRimeReplaceInputChecked(
    const RimeApi* api, RimeSessionId session, size_t pos, size_t count,
    RimeStringSlice replacement);
RIME_API Bool MinisRimeReplaceInputSlice(
    RimeSessionId session, size_t pos, size_t count, RimeStringSlice replacement);

/* The old four-argument surface is preserved here, NOT in RimeApi's slot 90.
 * Consumers must acquire this local versioned table explicitly.
 */
typedef struct {
  int data_size;
  unsigned int contract_version; /* 0 blocked; 1 UTF8_RANGE_END_CARET_V1 */
  Bool (*replace_input)(RimeSessionId session, size_t pos, size_t count,
                        const char* replacement);
} MinisRimeInputApi;
RIME_API const MinisRimeInputApi* minis_rime_input_get_api(void);

#ifdef __cplusplus
}
#endif
#endif
