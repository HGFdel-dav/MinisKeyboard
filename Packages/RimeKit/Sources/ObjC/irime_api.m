#import "irime_api.h"
#import "../C/rime_api.h"
#import "../C/rime_levers_api.h"
#import "../C/rime_input_compat.h"

static id<IRimeNotificationDelegate> notificationDelegate = nil;

static inline RimeApi *minis_rime_api(void) {
  return rime_get_api();
}

#define MINIS_RIME_HAS(api, fn) ((api) != NULL && RIME_API_AVAILABLE((api), fn))

// 定义加载模块
// static RIME_MODULE_LIST(hamster_modules, "default", "levers", "lua");

static void rimeNotificationHandler(void *contextObject,
                                    RimeSessionId sessionId,
                                    const char *messageType,
                                    const char *messageValue) {

  if (notificationDelegate == NULL || messageValue == NULL) {
    return;
  }

  // on deployment
  if (!strcmp(messageType, "deploy")) {

    if (!strcmp(messageValue, "start")) {
      [notificationDelegate onDeployStart];
      return;
    }

    if (!strcmp(messageValue, "success")) {
      [notificationDelegate onDeploySuccess];
      return;
    }

    if (!strcmp(messageValue, "failure")) {
      [notificationDelegate onDeployFailure];
      return;
    }

    return;
  }

  // TODO: 对context_object处理
  //  id app_delegate = (__bridge id)context_object;
  //  if (app_delegate && ![app_delegate enableNotifications]) {
  //    return;
  //  }

  // on loading schema
  if (!strcmp(messageType, "schema")) {
    [notificationDelegate
        onLoadingSchema:[NSString stringWithUTF8String:messageValue]];
    return;
  }

  // on changing mode:
  if (!strcmp(messageType, "option")) {
    [notificationDelegate
        onChangeMode:[NSString stringWithUTF8String:messageValue]];
    return;
  }
}

@implementation IRimeTraits

@synthesize sharedDataDir;
@synthesize userDataDir;
@synthesize distributionName;
@synthesize distributionCodeName;
@synthesize distributionVersion;
@synthesize appName;
@synthesize modules;
@synthesize minLogLevel;
@synthesize logDir;
@synthesize prebuiltDataDir;
@synthesize stagingDir;


- (void)rimeTraits:(RimeTraits *)traits {
  if (sharedDataDir != nil) {
    traits -> shared_data_dir = [sharedDataDir UTF8String];
  }
  if (userDataDir != nil) {
    traits -> user_data_dir = [userDataDir UTF8String];
  }
  if (distributionName != nil) {
    traits -> distribution_name = [distributionName UTF8String];
  }
  if (distributionCodeName != nil) {
    traits -> distribution_code_name = [distributionCodeName UTF8String];
  }
  if (distributionVersion != nil) {
    traits -> distribution_version = [distributionVersion UTF8String];
  }
  if (appName != nil) {
    traits -> app_name = [appName UTF8String];
  }
  // 模块定义
  // traits -> modules = hamster_modules;
  if (prebuiltDataDir != nil) {
    traits -> prebuilt_data_dir = [prebuiltDataDir UTF8String];
  }
  if (stagingDir != nil) {
    traits -> staging_dir = [stagingDir UTF8String];
  }
}

@end

@implementation IRimeSchema

@synthesize schemaId, schemaName;

- (id)initWithSchemaId:(NSString *)d andSchemaName:(NSString *)name {
  if ((self = [super init]) != nil) {
    schemaId = d;
    schemaName = name;
  }
  return self;
}

- (NSString *)description {
  return
      [NSString stringWithFormat:@"id = %@, name = %@", schemaId, schemaName];
}

@end

@implementation IRimeStatus

@synthesize schemaId, schemaName;
@synthesize isASCIIMode, isASCIIPunct, isComposing, isDisabled, isFullShape,
    isSimplified, isTraditional;

- (NSString *)description {
  return
      [NSString stringWithFormat:
                    @"<%@: %p, schemaId: %@, schemaName: %@, isASCIIMode: %d, "
                    @"isASCIIPunct: %d, isComposing: %d, isDisabled: %d, "
                    @"isFullShape: %d, isSimplified: %d, isTraditional: %d>",
                    NSStringFromClass([self class]), self, schemaId, schemaName,
                    isASCIIMode, isASCIIPunct, isComposing, isDisabled,
                    isFullShape, isSimplified, isTraditional];
}
@end

@implementation IRimeCandidate

@synthesize text, comment;

- (NSString *)description {
  return [NSString stringWithFormat:@"<%@: %p, text: %@, comment: %@>",
                                    NSStringFromClass([self class]), self, text,
                                    comment];
}

@end

@implementation IRimeMenu

@synthesize pageSize, pageNo, isLastPage, highlightedCandidateIndex,
    numCandidates;
@synthesize selectKeys;
@synthesize candidates;

- (NSString *)description {
  return [NSString
      stringWithFormat:@"<%@: %p, pageSize: %d, pageNo: %d, isLastPage: %@, "
                       @"highlightedCandidateIndex: %d, numCandidates %d,"
                       @"selectKeys: %@, candidates: %@>",
                       NSStringFromClass([self class]), self, pageSize, pageNo,
                       isLastPage ? @"true" : @"false",
                       highlightedCandidateIndex, numCandidates, selectKeys,
                       candidates];
}

@end

@implementation IRimeComposition

@synthesize length, cursorPos, selStart, selEnd, preedit;

- (NSString *)description {
  return
      [NSString stringWithFormat:@"<%@: %p, length: %d, cursorPos: %d, "
                                 @"selStart: %d, selEnd: %d, preedit: %@>",
                                 NSStringFromClass([self class]), self, length,
                                 cursorPos, selStart, selEnd, preedit];
}

@end

@implementation IRimeContext

@synthesize commitTextPreview;
@synthesize composition;
@synthesize menu;
@synthesize labels;

- (NSString *)description {
  return
      [NSString stringWithFormat:@"<%@: %p, commitTextPreview: %@, "
                                 @"composition: %@, labels: %@, menu: %@>",
                                 NSStringFromClass([self class]), self,
                                 commitTextPreview, composition, labels, menu];
}

@end

@implementation IRimeConfig {
  RimeConfig cfg;
}

- (id)initWithRimeConfig:(RimeConfig)c {
  if ((self = [super init]) != nil) {
    cfg = c;
  }
  return self;
}

- (void)closeConfig {
  RimeApi *api = minis_rime_api();
  if (MINIS_RIME_HAS(api, config_close)) {
    api->config_close(&cfg);
  }
}

- (NSString *)getString:(NSString *)key {
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    if (!MINIS_RIME_HAS(api, config_get_cstring) || key == nil) {
      return @"";
    }
    const char *c = api->config_get_cstring(&cfg, [key UTF8String]);
    if (!!c) {
      return [NSString stringWithUTF8String:c];
    }
    return @"";
  }
}

- (BOOL)getBool:(NSString *)key {
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    if (!MINIS_RIME_HAS(api, config_get_bool) || key == nil) {
      return FALSE;
    }
    Bool value;
    if (!!api->config_get_bool(&cfg, [key UTF8String], &value)) {
      return value;
    }
    return FALSE;
  }
}

- (int)getInt:(NSString *)key {
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    if (!MINIS_RIME_HAS(api, config_get_int) || key == nil) {
      return INT_MIN;
    }
    int value;
    if (!!api->config_get_int(&cfg, [key UTF8String], &value)) {
      return value;
    }
    return INT_MIN;
  }
}

- (BOOL)setInt:(NSString *)key value:(int)value {
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    if (!MINIS_RIME_HAS(api, config_set_int) || key == nil) {
      return FALSE;
    }
    return api->config_set_int(&cfg, [key UTF8String], value);
  }
}

- (double)getDouble:(NSString *)key {
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    if (!MINIS_RIME_HAS(api, config_get_double) || key == nil) {
      return DBL_MIN;
    }
    double value;
    if (!!api->config_get_double(&cfg, [key UTF8String], &value)) {
      return value;
    }
    return DBL_MIN;
  }
}

- (NSArray<IRimeConfigIteratorItem *> *)getItems:(NSString *)key {
  NSMutableArray<IRimeConfigIteratorItem *> *array = [NSMutableArray array];
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    if (MINIS_RIME_HAS(api, config_begin_list) &&
        MINIS_RIME_HAS(api, config_next) &&
        MINIS_RIME_HAS(api, config_end) &&
        key != nil) {
      RimeConfigIterator iterator;
      if (!!api->config_begin_list(&iterator, &cfg, [key UTF8String])) {
        while (api->config_next(&iterator)) {
          IRimeConfigIteratorItem *item = [[IRimeConfigIteratorItem alloc] init];
          [item setKey:[NSString stringWithUTF8String:iterator.key]];
          [item setPath:[NSString stringWithUTF8String:iterator.path]];
          [item setIndex:iterator.index];
          [array addObject:item];
        }
        api->config_end(&iterator);
      }
    }
  }
  return [NSArray arrayWithArray:array];
}

- (NSArray<IRimeConfigIteratorItem *> *)getMapValues:(NSString *)key {
  NSMutableArray<IRimeConfigIteratorItem *> *array = [NSMutableArray array];
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    if (MINIS_RIME_HAS(api, config_begin_map) &&
        MINIS_RIME_HAS(api, config_next) &&
        MINIS_RIME_HAS(api, config_end) &&
        key != nil) {
      RimeConfigIterator iterator;
      if (!!api->config_begin_map(&iterator, &cfg, [key UTF8String])) {
        while (api->config_next(&iterator)) {
          IRimeConfigIteratorItem *item = [[IRimeConfigIteratorItem alloc] init];
          [item setKey:[NSString stringWithUTF8String:iterator.key]];
          [item setPath:[NSString stringWithUTF8String:iterator.path]];
          [item setIndex:iterator.index];
          [array addObject:item];
        }
        api->config_end(&iterator);
      }
    }
  }
  return [NSArray arrayWithArray:array];
}

@end

@implementation IRimeConfigIteratorItem

@synthesize index, key, path;

- (NSString *)description {
  return [NSString stringWithFormat:@"<%@: %p, index: %d, key: %@, path: %@>",
                                    NSStringFromClass([self class]), self,
                                    index, key, path];
}

@end

// 获取 RimeLeversApi
static RimeLeversApi *get_levers(void) {
  RimeApi *api = minis_rime_api();
  if (!MINIS_RIME_HAS(api, find_module)) {
    return NULL;
  }
  RimeModule *module = api->find_module("levers");
  if (module == NULL || module->get_api == NULL) {
    return NULL;
  }
  return (RimeLeversApi *)(module->get_api());
}

// RimeEngin 实现

@implementation IRimeAPI

- (void)setNotificationDelegate:(id<IRimeNotificationDelegate>)delegate {
  notificationDelegate = delegate;
  RimeApi *api = minis_rime_api();
  if (MINIS_RIME_HAS(api, set_notification_handler)) {
    api->set_notification_handler(rimeNotificationHandler, (__bridge void *)self);
  }
}

- (void)setup:(IRimeTraits *)traits {
  RimeApi *api = minis_rime_api();
  if (!MINIS_RIME_HAS(api, setup)) {
    return;
  }
  RIME_STRUCT(RimeTraits, rimeTraits);
  [traits rimeTraits:&rimeTraits];
  api->setup(&rimeTraits);
}

- (void)initialize:(IRimeTraits *)traits {
  RimeApi *api = minis_rime_api();
  if (!MINIS_RIME_HAS(api, initialize)) {
    return;
  }
  if (traits == nil) {
    api->initialize(NULL);
  } else {
    RIME_STRUCT(RimeTraits, rimeTraits);
    [traits rimeTraits:&rimeTraits];
    api->initialize(&rimeTraits);
  }
}

- (void)finalize {
  RimeApi *api = minis_rime_api();
  if (MINIS_RIME_HAS(api, finalize)) {
    api->finalize();
  }
}

- (void)startMaintenance:(BOOL)fullCheck {
  RimeApi *api = minis_rime_api();
  if (!MINIS_RIME_HAS(api, start_maintenance) ||
      !MINIS_RIME_HAS(api, is_maintenance_mode)) {
    return;
  }
  // check for configuration updates
  if (api->start_maintenance((Bool)fullCheck) && api->is_maintenance_mode()) {
    // update squirrel config
    if (MINIS_RIME_HAS(api, join_maintenance_thread)) {
      api->join_maintenance_thread();
    }
    if (MINIS_RIME_HAS(api, deploy_config_file)) {
      api->deploy_config_file("squirrel.yaml", "config_version");
    }
  }
}

- (BOOL)preBuildAllSchemas {
  RimeApi *api = minis_rime_api();
  return MINIS_RIME_HAS(api, prebuild) ? api->prebuild() : NO;
}

- (void)deployerInitialize:(IRimeTraits *)traits {
  RimeApi *api = minis_rime_api();
  if (!MINIS_RIME_HAS(api, deployer_initialize)) {
    return;
  }
  if (traits == nil) {
    api->deployer_initialize(NULL);
  } else {
    RIME_STRUCT(RimeTraits, rimeTraits);
    [traits rimeTraits:&rimeTraits];
    api->deployer_initialize(&rimeTraits);
  }
}

- (BOOL)deploy {
  RimeApi *api = minis_rime_api();
  return MINIS_RIME_HAS(api, deploy) ? api->deploy() : NO;
}

// 对应lever/下deployment_task
- (BOOL)runTask:(NSString *)taskName {
  RimeApi *api = minis_rime_api();
  return (MINIS_RIME_HAS(api, run_task) && taskName != nil)
             ? api->run_task([taskName UTF8String])
             : NO;
}

- (BOOL)syncUserData {
  RimeApi *api = minis_rime_api();
  return MINIS_RIME_HAS(api, sync_user_data) ? api->sync_user_data() : NO;
}

- (RimeSessionId)createSession {
  // TODO: 这里在启动时容易发生 crash
  RimeApi *api = minis_rime_api();
  return MINIS_RIME_HAS(api, create_session) ? api->create_session() : 0;
}

- (BOOL)findSession:(RimeSessionId)session {
  RimeApi *api = minis_rime_api();
  return MINIS_RIME_HAS(api, find_session) ? api->find_session(session) : NO;
}

- (BOOL)destroySession:(RimeSessionId)session {
  RimeApi *api = minis_rime_api();
  return MINIS_RIME_HAS(api, destroy_session) ? api->destroy_session(session) : NO;
}

- (void)cleanAllSession {
  RimeApi *api = minis_rime_api();
  if (MINIS_RIME_HAS(api, cleanup_all_sessions)) {
    api->cleanup_all_sessions();
  }
}

- (BOOL)processKey:(NSString *)keyCode andSession:(RimeSessionId)session {
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    if (!MINIS_RIME_HAS(api, process_key) || keyCode == nil) {
      return NO;
    }
    const char *utf8 = [keyCode UTF8String];
    if (utf8 == NULL || utf8[0] == '\0') {
      return NO;
    }
    // TODO: code转换
    return api->process_key(session, (int)(unsigned char)utf8[0], 0);
  }
}

- (BOOL)processKeyCode:(int)code
              modifier:(int)modifier
            andSession:(RimeSessionId)session {
  RimeApi *api = minis_rime_api();
  return MINIS_RIME_HAS(api, process_key) ? api->process_key(session, code, modifier) : NO;
}

- (BOOL)inputReplacementContractEnabled {
  return MinisRimeInputContractEnabled();
}

- (BOOL)inputReplacementAvailable {
  return MinisRimeInputContractEnabled() && MinisRimeInputAPIAvailable(rime_get_api());
}

- (BOOL)replaceInputKeys:(NSString *)keys withStartPos:(int)pos AndCount:(int)length AndSession:(RimeSessionId)session {
  // Validate signed values BEFORE conversion to size_t. Do not truncate an
  // embedded U+0000 via UTF8String/strlen, or create a missing session here.
  if (keys == nil || pos < 0 || length < 0 || session == 0) {
    return NO;
  }
  NSData *utf8 = [keys dataUsingEncoding:NSUTF8StringEncoding allowLossyConversion:NO];
  if (utf8 == nil) {
    return NO;
  }
  RimeStringSlice replacement = {utf8.length ? utf8.bytes : "", utf8.length};
  return MinisRimeReplaceInputSlice(session, (size_t)pos, (size_t)length, replacement);
}

- (NSArray<IRimeCandidate *> *)getCandidateList:(RimeSessionId)session {
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    if (!MINIS_RIME_HAS(api, candidate_list_begin) ||
        !MINIS_RIME_HAS(api, candidate_list_next) ||
        !MINIS_RIME_HAS(api, candidate_list_end)) {
      return [NSArray array];
    }
    RimeCandidateListIterator iterator = {0};
    if (!api->candidate_list_begin(session, &iterator)) {
      return [NSArray array];
    }

    NSMutableArray<IRimeCandidate *> *list = [NSMutableArray array];
    while (api->candidate_list_next(&iterator)) {
      IRimeCandidate *candidate = [[IRimeCandidate alloc] init];
      [candidate setText:@(iterator.candidate.text)];
      [candidate setComment:iterator.candidate.comment
                                ? @(iterator.candidate.comment)
                                : @""];
      [list addObject:candidate];
    }
    api->candidate_list_end(&iterator);
    return [NSArray arrayWithArray:list];
  }
}

- (NSArray<IRimeCandidate *> *)getCandidateWithIndex:(int)index
                                            andCount:(int)count
                                          andSession:(RimeSessionId)session {
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    if (!MINIS_RIME_HAS(api, candidate_list_from_index) ||
        !MINIS_RIME_HAS(api, candidate_list_next) ||
        !MINIS_RIME_HAS(api, candidate_list_end)) {
      return [NSArray array];
    }
    RimeCandidateListIterator iterator = {0};
    if (!api->candidate_list_from_index(session, &iterator, index)) {
#if DEBUG
      NSLog(@"get candidate list error");
#endif
      return [NSArray array];
    }

    NSMutableArray<IRimeCandidate *> *candidates = [NSMutableArray array];
    int maxIndex = index + count;
    while (api->candidate_list_next(&iterator)) {
      if (iterator.index >= maxIndex) {
        break;
      }

      IRimeCandidate *candidate = [[IRimeCandidate alloc] init];
      [candidate setText:@(iterator.candidate.text)];
      [candidate setComment:iterator.candidate.comment
                                ? @(iterator.candidate.comment)
                                : @""];
      [candidates addObject:candidate];
    }
    api->candidate_list_end(&iterator);
    return [NSArray arrayWithArray:candidates];
  }
}

- (BOOL)selectCandidate:(RimeSessionId)session andIndex:(int)index {
  RimeApi *api = minis_rime_api();
  return MINIS_RIME_HAS(api, select_candidate) ? api->select_candidate(session, index) : NO;
}

- (BOOL)deleteCandidate:(RimeSessionId)session andIndex:(int)index {
  RimeApi *api = minis_rime_api();
  return MINIS_RIME_HAS(api, delete_candidate) ? api->delete_candidate(session, index) : NO;
}

- (NSString *)getInput:(RimeSessionId)session {
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    if (!MINIS_RIME_HAS(api, get_input)) {
      return @"";
    }
    const char *input = api->get_input(session);
    return input ? @(input) : @("");
  }
}

- (NSString *)getCommit:(RimeSessionId)session {
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    if (!MINIS_RIME_HAS(api, get_commit) || !MINIS_RIME_HAS(api, free_commit)) {
      return @"";
    }
    RIME_STRUCT(RimeCommit, rimeCommit);
    if (!api->get_commit(session, &rimeCommit)) {
      return @"";
    }
    NSString *commitText = rimeCommit.text ? @(rimeCommit.text) : @"";
    api->free_commit(&rimeCommit);
    return commitText;
  }
}

- (BOOL)commitComposition:(RimeSessionId)session {
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    return MINIS_RIME_HAS(api, commit_composition) ? api->commit_composition(session) : NO;
  }
}

- (void)cleanComposition:(RimeSessionId)session {
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    if (MINIS_RIME_HAS(api, clear_composition)) {
      api->clear_composition(session);
    }
  }
}

- (IRimeStatus *)getStatus:(RimeSessionId)session {
  IRimeStatus *status = [[IRimeStatus alloc] init];
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    RIME_STRUCT(RimeStatus, rimeStatus);
    if (MINIS_RIME_HAS(api, get_status) && api->get_status(session, &rimeStatus)) {
      [status setSchemaId:rimeStatus.schema_id ? @(rimeStatus.schema_id) : @""];
      [status setSchemaName:rimeStatus.schema_name ? @(rimeStatus.schema_name)
                                                   : @""];
      [status setIsASCIIMode:rimeStatus.is_ascii_mode > 0];
      [status setIsASCIIPunct:rimeStatus.is_ascii_punct > 0];
      [status setIsComposing:rimeStatus.is_composing > 0];
      [status setIsDisabled:rimeStatus.is_disabled > 0];
      [status setIsFullShape:rimeStatus.is_full_shape > 0];
      [status setIsSimplified:rimeStatus.is_simplified > 0];
      [status setIsTraditional:rimeStatus.is_traditional > 0];
      if (MINIS_RIME_HAS(api, free_status)) {
        api->free_status(&rimeStatus);
      }
    } else {
      [status setSchemaId:@""];
      [status setSchemaName:@""];
    }
  }
  return status;
}

- (IRimeContext *)getContext:(RimeSessionId)session {
  IRimeContext *context = [[IRimeContext alloc] init];

  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    RIME_STRUCT(RimeContext, ctx);
    if (MINIS_RIME_HAS(api, get_context) && api->get_context(session, &ctx)) {

      const char *candidatePreview = ctx.commit_text_preview;
      [context
          setCommitTextPreview:candidatePreview ? @(candidatePreview) : @""];

      // composition
      IRimeComposition *composition = [[IRimeComposition alloc] init];
      [composition setLength:ctx.composition.length];
      [composition setCursorPos:ctx.composition.cursor_pos];
      [composition setSelStart:ctx.composition.sel_start];
      [composition setSelEnd:ctx.composition.sel_end];
      const char *preedit = ctx.composition.preedit;
      [composition setPreedit:preedit ? @(preedit) : @""];
      [context setComposition:composition];

      if (ctx.select_labels) {
        NSMutableArray *selectLabels = [NSMutableArray array];
        for (int i = 0; i < ctx.menu.page_size; ++i) {
          char *label_str = ctx.select_labels[i];
          [selectLabels addObject:@(label_str)];
        }
        [context setLabels:[NSArray arrayWithArray:selectLabels]];
      } else {
        [context setLabels:@[]];
      }

      // menu
      IRimeMenu *menu = [[IRimeMenu alloc] init];
      [menu setPageNo:ctx.menu.page_no];
      [menu setPageSize:ctx.menu.page_size];
      [menu setIsLastPage:ctx.menu.is_last_page];
      [menu setHighlightedCandidateIndex:ctx.menu.highlighted_candidate_index];
      [menu setNumCandidates:ctx.menu.num_candidates];
      [menu setSelectKeys:ctx.menu.select_keys ? @(ctx.menu.select_keys) : @""];

      NSMutableArray<IRimeCandidate *> *candidates = [NSMutableArray array];
      for (int i = 0; i < ctx.menu.num_candidates; i++) {
        IRimeCandidate *candidate = [[IRimeCandidate alloc] init];
        [candidate setText:@(ctx.menu.candidates[i].text)];
        [candidate setComment:ctx.menu.candidates[i].comment
                                  ? @(ctx.menu.candidates[i].comment)
                                  : @""];
        [candidates addObject:candidate];
      }
      [menu setCandidates:[NSArray arrayWithArray:candidates]];
      [context setMenu:menu];

      if (MINIS_RIME_HAS(api, free_context)) {
        api->free_context(&ctx);
      }
    }
  }
  return context;
}

- (int) getCaretPosition:(RimeSessionId)session {
  RimeApi *api = minis_rime_api();
  if (!MINIS_RIME_HAS(api, get_caret_pos)) {
    return 0;
  }
  size_t pos = api->get_caret_pos(session);
  return (int)pos;
}

- (void)setCaretPosition:(int)pos withSession:(RimeSessionId)session {
  RimeApi *api = minis_rime_api();
  if (MINIS_RIME_HAS(api, set_caret_pos)) {
    api->set_caret_pos(session, (size_t)pos);
  }
}

// MARK: Schema
- (NSArray<IRimeSchema *> *)schemaList {
  RimeApi *api = minis_rime_api();
  if (!MINIS_RIME_HAS(api, get_schema_list) || !MINIS_RIME_HAS(api, free_schema_list)) {
    return [NSArray array];
  }
  RimeSchemaList list = {0};
  if (api->get_schema_list(&list)) {
    size_t count = list.size;
    NSMutableArray *r = [NSMutableArray arrayWithCapacity:count];
    RimeSchemaListItem *items = list.list;
    for (int i = 0; i < count; i++) {
      RimeSchemaListItem item = items[i];
      [r addObject:[[IRimeSchema alloc] initWithSchemaId:@(item.schema_id)
                                           andSchemaName:@(item.name)]];
    }
    api->free_schema_list(&list);
    return [NSArray arrayWithArray:r];
  }
  return [NSArray array];
}

- (IRimeSchema *)currentSchema:(RimeSessionId)session {
  @autoreleasepool {
    IRimeSchema *s = [[IRimeSchema alloc] init];
    RimeApi *api = minis_rime_api();
    RIME_STRUCT(RimeStatus, rimeStatus);
    if (MINIS_RIME_HAS(api, get_status) && api->get_status(session, &rimeStatus)) {
      [s setSchemaId:rimeStatus.schema_id ? @(rimeStatus.schema_id) : @""];
      [s setSchemaName:rimeStatus.schema_name ? @(rimeStatus.schema_name) : @""];
      if (MINIS_RIME_HAS(api, free_status)) {
        api->free_status(&rimeStatus);
      }
    }
    return s;
  }
}

- (BOOL)selectSchema:(RimeSessionId)session andSchemaId:(NSString *)schemaId {
  RimeApi *api = minis_rime_api();
  return (MINIS_RIME_HAS(api, select_schema) && schemaId != nil)
             ? api->select_schema(session, [schemaId UTF8String])
             : NO;
}

// MARK: Configuration
- (BOOL)getOption:(RimeSessionId)session andOption:(NSString *)option {
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    return (MINIS_RIME_HAS(api, get_option) && option != nil)
               ? api->get_option(session, [option UTF8String])
               : NO;
  }
}
- (void)setOption:(RimeSessionId)session
        andOption:(NSString *)option
         andValue:(BOOL)value {
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    if (MINIS_RIME_HAS(api, set_option) && option != nil) {
      api->set_option(session, [option UTF8String], value ? True : False);
    }
  }
}
- (IRimeConfig *)openConfig:(NSString *)configId {
  IRimeConfig *cfg = nil;
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    RimeConfig config;
    if (MINIS_RIME_HAS(api, config_open) && configId != nil &&
        !!api->config_open([configId UTF8String], &config)) {
      cfg = [[IRimeConfig alloc] initWithRimeConfig:config];
    }
  }
  return cfg;
}

- (IRimeConfig *)openSchema:(NSString *)schemaId {
  IRimeConfig *cfg = nil;
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    RimeConfig config;
    if (MINIS_RIME_HAS(api, schema_open) && schemaId != nil &&
        !!api->schema_open([schemaId UTF8String], &config)) {
      cfg = [[IRimeConfig alloc] initWithRimeConfig:config];
    }
  }
  return cfg;
}

- (IRimeConfig *)openUserConfig:(NSString *)configId {
  IRimeConfig *cfg = nil;
  @autoreleasepool {
    RimeApi *api = minis_rime_api();
    RimeConfig config;
    if (MINIS_RIME_HAS(api, user_config_open) && configId != nil &&
        !!api->user_config_open([configId UTF8String], &config)) {
      cfg = [[IRimeConfig alloc] initWithRimeConfig:config];
    }
  }
  return cfg;
}

- (void)simulateKeySequence:(NSString *)keys andSession:(RimeSessionId)session {
  NSLog(@"input keys = %@", keys);
  RimeApi *api = minis_rime_api();
  if (!MINIS_RIME_HAS(api, simulate_key_sequence) || keys == nil) {
    return;
  }
  const char *codes = [keys UTF8String];
  api->simulate_key_sequence(session, codes);
}

- (NSArray<IRimeSchema *> *)getAvailableRimeSchemaList {
  NSMutableArray *r = [NSMutableArray array];
  @autoreleasepool {
    RimeLeversApi *levers = get_levers();
    if (!levers) {
      return [NSArray array];
    }
    RimeSwitcherSettings *switcher = levers->switcher_settings_init();
    RimeSchemaList list = {0};
    levers->load_settings((RimeCustomSettings *)switcher);
    levers->get_available_schema_list(switcher, &list);

    size_t count = list.size;
    RimeSchemaListItem *items = list.list;
    for (int i = 0; i < count; i++) {
      RimeSchemaListItem item = items[i];
      [r addObject:[[IRimeSchema alloc] initWithSchemaId:@(item.schema_id)
                                           andSchemaName:@(item.name)]];
    }

    levers->schema_list_destroy(&list);
    levers->custom_settings_destroy((RimeCustomSettings *)switcher);
  }
  return [NSArray arrayWithArray:r];
}

- (NSArray<IRimeSchema *> *)getSelectedRimeSchemaList {
  NSMutableArray *r = [NSMutableArray array];

  @autoreleasepool {
    RimeLeversApi *levers = get_levers();
    if (!levers) {
      return [NSArray array];
    }
    RimeSwitcherSettings *switcher = levers->switcher_settings_init();
    RimeSchemaList list = {0};
    levers->load_settings((RimeCustomSettings *)switcher);
    levers->get_selected_schema_list(switcher, &list);

    size_t count = list.size;
    RimeSchemaListItem *items = list.list;
    for (int i = 0; i < count; i++) {
      RimeSchemaListItem item = items[i];
      [r addObject:[[IRimeSchema alloc]
                       initWithSchemaId:@(item.schema_id)
                          andSchemaName:item.name ? @(item.name) : @""]];
    }

    levers->schema_list_destroy(&list);
    levers->custom_settings_destroy((RimeCustomSettings *)switcher);
  }

  return [NSArray arrayWithArray:r];
}

- (BOOL)selectRimeSchemas:(NSArray<NSString *> *)schemas {
  @autoreleasepool {
    RimeLeversApi *levers = get_levers();
    if (!levers) {
      return NO;
    }
    int count = (int)schemas.count;
    const char *entries[count > 0 ? count : 1];
    for (int i = 0; i < count; i++) {
      entries[i] = [schemas[i] UTF8String];
    }

    RimeSwitcherSettings *switcher = levers->switcher_settings_init();
    levers->load_settings((RimeCustomSettings *)switcher);
    BOOL handled = levers->select_schemas(switcher, entries, count);
    levers->save_settings((RimeCustomSettings *)switcher);
    levers->custom_settings_destroy((RimeCustomSettings *)switcher);
    return handled;
  }
}

- (NSString *)getHotkeys {
  RimeLeversApi *levers = get_levers();
  if (!levers) {
    return @"";
  }
  RimeSwitcherSettings *switcher = levers->switcher_settings_init();
  levers->load_settings((RimeCustomSettings *)switcher);
  const char *hotkeys = levers->get_hotkeys(switcher);
  NSString *key = hotkeys ? [NSString stringWithUTF8String:hotkeys] : @"";
  levers->custom_settings_destroy((RimeCustomSettings *)switcher);
  return key;
}

- (BOOL) isFirstRun {
  RimeLeversApi *levers = get_levers();
  if (!levers) {
    return NO;
  }
  RimeSwitcherSettings *switcher = levers->switcher_settings_init();
  levers->load_settings((RimeCustomSettings *)switcher);
  BOOL isFirstRun = levers->is_first_run((RimeCustomSettings *)switcher);
  levers->custom_settings_destroy((RimeCustomSettings *)switcher);
  return isFirstRun;
}

- (BOOL) customize:(NSString *)key boolValue:(BOOL) value {
  RimeLeversApi *levers = get_levers();
  if (!levers || key == nil) {
    return NO;
  }
  RimeCustomSettings *switcher = (RimeCustomSettings *)(levers->switcher_settings_init());
  BOOL handled = False;
  if (levers->customize_bool(switcher, [key UTF8String], value)) {
    handled = levers->save_settings(switcher);
  }
  levers->custom_settings_destroy(switcher);
  return handled;
}

- (BOOL) customize:(NSString *)key stringValue:(NSString *) value {
  RimeLeversApi *levers = get_levers();
  if (!levers || key == nil || value == nil) {
    return NO;
  }
  RimeCustomSettings *switcher = (RimeCustomSettings *)(levers->switcher_settings_init());
  BOOL handled = False;
  if (levers->customize_string(switcher, [key UTF8String], [value UTF8String])) {
    handled = levers->save_settings(switcher);
  }
  levers->custom_settings_destroy(switcher);
  return handled;
}

- (NSString *) getCustomize:(NSString *)key {
  NSString *value = NULL;
  RimeApi *api = minis_rime_api();
  if (!MINIS_RIME_HAS(api, user_config_open) ||
      !MINIS_RIME_HAS(api, config_get_cstring) ||
      !MINIS_RIME_HAS(api, config_close) ||
      key == nil) {
    return value;
  }
  RimeConfig config;
  if (api->user_config_open([@"default.custom" UTF8String], &config)) {
    const char *c = api->config_get_cstring(&config, [key UTF8String]);
    if (c) {
      value = [NSString stringWithUTF8String:c];
    }
    api->config_close(&config);
  }
  return value;
}

- (NSString *) getStateLabelAbbreviated:(RimeSessionId) session optionName:(NSString *) option state:(BOOL)state abbreviated:(BOOL)abbreviated {
  RimeApi *api = minis_rime_api();
  if (!MINIS_RIME_HAS(api, get_state_label_abbreviated) || option == nil) {
    return @"";
  }
  struct rime_string_slice_t stateLabel = api->get_state_label_abbreviated(session, [option UTF8String], state ? 1 : 0, abbreviated ? 1 : 0);
  return stateLabel.str ? [NSString stringWithUTF8String: stateLabel.str] : @"";
}

@end
