/* Tests execute the real production .c with a deliberately small fake Rime
 * table. They are NOT librime integration or selected-segment proof.
 */
#include "rime_input_compat.h"
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static RimeApi engine;
static char* raw;
static size_t caret;
static int active, reject_write, updates, writes, forbidden, api_reads;
static int assertions, tests;
static const char* version_string;
static int fail_allocation;

#ifdef MINIS_RIME_TEST_WRAP_MALLOC
#ifdef __cplusplus
extern "C" {
#endif
void* __real_malloc(size_t size);
void* __wrap_malloc(size_t size) {
  return fail_allocation ? NULL : __real_malloc(size);
}
#ifdef __cplusplus
}
#endif
#endif

#define CHECK(x) do { ++assertions; if (!(x)) { \
  fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
static const char* version(void) { return version_string; }
static Bool find(RimeSessionId session) { return active && session == 7; }
static const char* input(RimeSessionId session) { return find(session) ? raw : NULL; }
static size_t get_caret(RimeSessionId session) { return find(session) ? caret : 0; }
static Bool set_input(RimeSessionId session, const char* value) {
  ++writes;
  if (!find(session) || reject_write)
    return False;
  char* copy = strdup(value);
  CHECK(copy != NULL);
  free(raw); /* poisons engine-owned aliases under ASan */
  raw = copy;
  caret = strlen(raw);
  ++updates;
  return True;
}
static void set_caret(RimeSessionId s, size_t p) { (void)s; (void)p; ++forbidden; }
static void clear(RimeSessionId s) { (void)s; ++forbidden; }
static Bool commit(RimeSessionId s) { (void)s; ++forbidden; return False; }
RimeApi* rime_get_api(void) { ++api_reads; return &engine; }

static void reset(const char* text, size_t old_caret) {
  fail_allocation = 0;
  free(raw);
  raw = strdup(text);
  CHECK(raw != NULL);
  caret = old_caret;
  active = 1;
  reject_write = updates = writes = forbidden = api_reads = 0;
  version_string = MINIS_RIME_INPUT_VERSION;
  memset(&engine, 0, sizeof(engine));
  RIME_STRUCT_INIT(RimeApi, engine);
  engine.get_version = version;
  engine.find_session = find;
  engine.get_input = input;
  engine.get_caret_pos = get_caret;
  engine.set_input = set_input;
  engine.set_caret_pos = set_caret;
  engine.clear_composition = clear;
  engine.commit_composition = commit;
}
static RimeStringSlice slice(const char* text) {
  RimeStringSlice s = {text, text ? strlen(text) : 0};
  return s;
}
#if MINIS_RIME_REPLACE_CONTRACT == 1
static void success(const char* old, size_t p, size_t n, const char* repl,
                    const char* expected, size_t old_caret) {
  ++tests;
  reset(old, old_caret);
  CHECK(MinisRimeReplaceInputChecked(&engine, 7, p, n, slice(repl)) == MinisRimeInputOK);
  CHECK(strcmp(raw, expected) == 0);
  CHECK(caret == strlen(expected));
  CHECK(writes == 1 && updates == 1 && forbidden == 0);
}
static void failure(size_t p, size_t n, RimeStringSlice repl,
                    MinisRimeInputResult result) {
  ++tests;
  char* original = strdup(raw);
  size_t old_caret = caret;
  CHECK(original != NULL);
  CHECK(MinisRimeReplaceInputChecked(&engine, 7, p, n, repl) == result);
  CHECK(strcmp(raw, original) == 0 && caret == old_caret);
  CHECK(updates == 0 && forbidden == 0);
  free(original);
}
static void enabled_tests(void) {
  success("abc", 3, 0, "d", "abcd", 3); /* normal append */
  success("abc", 0, 0, "z", "zabc", 0);
  success("abc", 1, 0, "XY", "aXYbc", 2);
  success("abcdef", 2, 2, "XY", "abXYef", 6);
  success("abcdef", 2, 2, "X", "abXef", 6);
  success("abcdef", 2, 2, "XYZ", "abXYZef", 6);
  success("abcdef", 2, 2, "", "abef", 6);
  success("abcdef", 0, 6, "", "", 6);
  success("", 0, 0, "", "", 0);
  success("", 0, 0, "中", "中", 0);
  success("a中b文c", 1, 3, "国", "a国b文c", 9);
  success("a中b", 1, 3, "XYZW", "aXYZWb", 5);
  success("中a", 3, 0, "文", "中文a", 4);
  success("a😀b", 1, 4, "中文", "a中文b", 6);
  success("aé文z", 1, 5, "x", "axz", 7);
  success("e\xcc\x81x", 1, 2, "", "ex", 4); /* codepoints, not graphemes */
  success("abcdef", 2, 2, "X", "abXef", 1); /* caret before range */
  success("abcdef", 2, 2, "X", "abXef", 3); /* caret inside range */
  success("abcdef", 2, 2, "X", "abXef", 5); /* caret after range */
  success("8264524", 0, 4, "tang", "tang524", 7); /* T9 select */
  success("tang524", 0, 4, "8264", "8264524", 7); /* cancellation/reverse */
  /* A T9 refinement/reversal must leave the remaining input active and the
   * next ordinary key appending, not inserted before the trailing digits. */
  reset("8264524", 7);
  ++tests;
  CHECK(RimeReplaceInput(7, 0, 4, "tang"));
  CHECK(caret == 7 && strcmp(raw, "tang524") == 0);
  CHECK(RimeReplaceInput(7, 0, 4, "8264"));
  CHECK(caret == 7 && strcmp(raw, "8264524") == 0);
  CHECK(RimeReplaceInput(7, caret, 0, "2"));
  CHECK(caret == 8 && strcmp(raw, "82645242") == 0);
  CHECK(writes == 3 && updates == 3 && forbidden == 0);
  success("abc", 0, 3, "abc", "abc", 1); /* no-op still exactly one update */

  reset("abc", 2);
  failure(4, 0, slice("x"), MinisRimeInputInvalidRange);
  CHECK(writes == 0);
  failure(2, 2, slice("x"), MinisRimeInputInvalidRange);
  failure(SIZE_MAX, 0, slice("x"), MinisRimeInputInvalidRange);
  failure(1, SIZE_MAX, slice("x"), MinisRimeInputInvalidRange);
  RimeStringSlice overflow = {"x", SIZE_MAX};
  failure(0, 0, overflow, MinisRimeInputInvalidRange); /* never read huge slice */
  RimeStringSlice null_data = {NULL, 1};
  failure(0, 0, null_data, MinisRimeInputInvalidArgument);
  RimeStringSlice embedded_nul = {"a\0b", 3};
  failure(0, 0, embedded_nul, MinisRimeInputInvalidUTF8);
  const char* bad[] = {"\x80", "\xc0\xaf", "\xc2", "\xe0\x80\xaf",
                       "\xed\xa0\x80", "\xf0\x80\x80\x80",
                       "\xf4\x90\x80\x80", "\xf5\x80\x80\x80",
                       "\xe4\xb8", "\xe4\x20\xad"};
  for (size_t i = 0; i < sizeof(bad) / sizeof(bad[0]); ++i)
    failure(0, 0, slice(bad[i]), MinisRimeInputInvalidUTF8);
  reset("a中b", 5);
  failure(2, 1, slice("x"), MinisRimeInputInvalidRange);
  failure(1, 2, slice("x"), MinisRimeInputInvalidRange);
  reset("a\x80z", 3);
  failure(0, 0, slice("x"), MinisRimeInputInvalidUTF8);
  reset("a中b", 2);
  failure(0, 0, slice("x"), MinisRimeInputInvalidRange); /* caret mid UTF8 */
  reset("abc", 4);
  failure(0, 0, slice("x"), MinisRimeInputInvalidRange);
  reset("abc", 2);
  active = 0;
  failure(0, 0, slice("x"), MinisRimeInputInvalidSession);
  reset("abc", 2);
  ++tests;
  CHECK(MinisRimeReplaceInputChecked(&engine, 0, 0, 0, slice("x")) == MinisRimeInputInvalidSession);
  CHECK(writes == 0 && updates == 0);
  reset("abc", 2);
  reject_write = 1;
  failure(0, 1, slice("x"), MinisRimeInputEngineRejected);
  CHECK(writes == 1);
#ifdef MINIS_RIME_TEST_WRAP_MALLOC
  reset("abc", 2);
  fail_allocation = 1;
  ++tests;
  CHECK(MinisRimeReplaceInputChecked(&engine, 7, 0, 1, slice("x")) == MinisRimeInputNoMemory);
  fail_allocation = 0;
  CHECK(strcmp(raw, "abc") == 0 && caret == 2 && writes == 0);
#endif

  /* Feature detection: version must reject legacy slot BEFORE calling it. */
  const char* bad_versions[] = {"1.8.5", "1.10.0", "1.18.0-custom", "", NULL};
  for (size_t i = 0; i < sizeof(bad_versions) / sizeof(bad_versions[0]); ++i) {
    reset("abc", 2);
    version_string = bad_versions[i];
    failure(0, 1, slice("x"), MinisRimeInputUnsupportedAPI);
    CHECK(writes == 0);
  }
  reset("abc", 2);
  engine.get_version = NULL;
  failure(0, 1, slice("x"), MinisRimeInputUnsupportedAPI);
  reset("abc", 2);
  engine.find_session = NULL;
  failure(0, 1, slice("x"), MinisRimeInputUnsupportedAPI);
  reset("abc", 2);
  engine.get_input = NULL;
  failure(0, 1, slice("x"), MinisRimeInputUnsupportedAPI);
  reset("abc", 2);
  engine.get_caret_pos = NULL;
  failure(0, 1, slice("x"), MinisRimeInputUnsupportedAPI);
  reset("abc", 2);
  engine.set_input = NULL;
  failure(0, 1, slice("x"), MinisRimeInputUnsupportedAPI);
  reset("abc", 2);
  engine.data_size = -1;
  failure(0, 1, slice("x"), MinisRimeInputUnsupportedAPI);
  ++tests;
  CHECK(!MinisRimeInputAPIAvailable(NULL));
  CHECK(MinisRimeReplaceInputChecked(NULL, 7, 0, 0, slice("x")) == MinisRimeInputUnsupportedAPI);

  /* Physically truncated table, including partial pointer. ASan guards reads. */
  const size_t cutoffs[] = {sizeof(int), offsetof(RimeApi, get_version),
      offsetof(RimeApi, get_version) + sizeof(engine.get_version) - 1,
      offsetof(RimeApi, set_input),
      offsetof(RimeApi, set_input) + sizeof(engine.set_input) - 1};
  for (size_t i = 0; i < sizeof(cutoffs) / sizeof(cutoffs[0]); ++i) {
    reset("abc", 2);
    size_t size = cutoffs[i];
    RimeApi* tiny = (RimeApi*)malloc(size);
    CHECK(tiny != NULL);
    memcpy(tiny, &engine, size);
    tiny->data_size = (int)(size - sizeof(int));
    ++tests;
    CHECK(!MinisRimeInputAPIAvailable(tiny));
    CHECK(MinisRimeReplaceInputChecked(tiny, 7, 0, 1, slice("x")) == MinisRimeInputUnsupportedAPI);
    CHECK(writes == 0);
    free(tiny);
  }
  reset("abc", 2);
  engine.data_size = (int)(offsetof(RimeApi, set_input) +
      sizeof(engine.set_input) - sizeof(int));
  ++tests;
  CHECK(MinisRimeInputAPIAvailable(&engine)); /* complete required prefix enough */

  /* Aliasing is supported: set_input invalidates input only after copy. */
  reset("abcdef", 6);
  RimeStringSlice alias = {raw + 2, 3};
  ++tests;
  CHECK(MinisRimeReplaceInputChecked(&engine, 7, 0, 2, alias) == MinisRimeInputOK);
  CHECK(strcmp(raw, "cdecdef") == 0 && updates == 1 && forbidden == 0);
  reset("abc", 3);
  ++tests;
  CHECK(RimeReplaceInput(7, 1, 1, "中"));
  CHECK(strcmp(raw, "a中c") == 0 && api_reads == 1);
  CHECK(!RimeReplaceInput(7, 0, 1, NULL));
  reset("abc", 3);
  ++tests;
  CHECK(minis_rime_input_get_api()->contract_version == 1);
  CHECK(minis_rime_input_get_api()->replace_input(7, 3, 0, "d"));
  CHECK(strcmp(raw, "abcd") == 0);
  reset("abc", 3);
  ++tests;
  RimeStringSlice empty = {NULL, 0};
  CHECK(MinisRimeReplaceInputSlice(7, 0, 3, empty));
  CHECK(strcmp(raw, "") == 0 && caret == 0);
}
#endif

int main(void) {
#if MINIS_RIME_REPLACE_CONTRACT == 1
  enabled_tests();
#else
  reset("abc", 2);
  ++tests;
  CHECK(!MinisRimeInputContractEnabled());
  CHECK(MinisRimeReplaceInputChecked(&engine, 7, 0, 1, slice("x")) == MinisRimeInputBlockedContract);
  CHECK(!RimeReplaceInput(7, 0, 1, "x"));
  CHECK(!MinisRimeReplaceInputSlice(7, 0, 1, slice("x")));
  CHECK(minis_rime_input_get_api()->contract_version == 0);
  CHECK(!minis_rime_input_get_api()->replace_input(7, 0, 1, "x"));
  CHECK(strcmp(raw, "abc") == 0 && caret == 2);
  CHECK(api_reads == 0 && writes == 0 && updates == 0 && forbidden == 0);
#endif
  free(raw);
  printf("{\"status\":\"PASS\",\"tests\":%d,\"assertions\":%d,\"contract\":%d,\"real_rime\":false}\n",
         tests, assertions, MINIS_RIME_REPLACE_CONTRACT);
  return tests > 0 ? 0 : 1;
}
