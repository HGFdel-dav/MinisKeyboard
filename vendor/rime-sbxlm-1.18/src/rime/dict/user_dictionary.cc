//
// Copyright RIME Developers
// Distributed under the BSD License
//
// 2011-10-30 GONG Chen <chen.sst@gmail.com>
//
#include <algorithm>
#include <cfloat>
#include <cmath>
#include <mutex>
#include <utf8.h>
#include <boost/regex.hpp>
#include <boost/algorithm/string.hpp>
#include <boost/scope_exit.hpp>
#include <rime/common.h>
#include <rime/language.h>
#include <rime/schema.h>
#include <rime/service.h>
#include <rime/ticket.h>
#include <rime/algo/dynamics.h>
#include <rime/algo/syllabifier.h>
#include <rime/algo/strings.h>
#include <rime/dict/db.h>
#include <rime/dict/table.h>
#include <rime/dict/user_dictionary.h>
#include <rime/dict/vocabulary.h>
#include <rime/gear/unity_table_encoder.h>

namespace rime {

struct DfsState {
  size_t depth_limit;
  size_t predict_word_from_depth;
  TickCount present_tick;
  Code code;
  vector<double> credibility;
  vector<double> quality_len;
  hash_map<int, DictEntryList> query_result;
  an<DbAccessor> accessor;
  string key;
  string value;

  size_t depth() const { return code.size(); }

  bool IsExactMatch(const string& prefix) {
    return boost::starts_with(key, prefix + '\t');
  }

  bool IsPrefixMatch(const string& prefix) {
    return boost::starts_with(key, prefix);
  }
  void RecruitEntry(size_t pos,
                    hash_map<string, SyllableId>* syllabary = nullptr);
  bool NextEntry() {
    if (!accessor->GetNextRecord(&key, &value)) {
      key.clear();
      value.clear();
      return false;  // reached the end
    }
    return true;
  }

  bool ForwardScan(const string& prefix) {
    if (!accessor->Jump(prefix)) {
      return false;
    }
    return NextEntry();
  }

  bool Backdate(const string& prefix) {
    DLOG(INFO) << "backdate; prefix: " << prefix;
    if (!accessor->Reset()) {
      LOG(WARNING) << "backdating failed for '" << prefix << "'.";
      return false;
    }
    return NextEntry();
  }
};

void DfsState::RecruitEntry(size_t pos,
                            hash_map<string, SyllableId>* syllabary) {
  string full_code;
  auto e = UserDictionary::CreateDictEntry(
      key, value, present_tick, credibility.back(), quality_len.back(),
      syllabary ? &full_code : nullptr);
  if (e) {
    if (syllabary) {
      vector<string> syllables =
          strings::split(full_code, " ", strings::SplitBehavior::SkipToken);
      Code numeric_code;
      for (auto s = syllables.begin(); s != syllables.end(); ++s) {
        auto found = syllabary->find(*s);
        if (found == syllabary->end()) {
          LOG(ERROR) << "failed to recruit dict entry '" << e->text
                     << "', unrecognized syllable: " << *s;
          return;
        }
        numeric_code.push_back(found->second);
      }
      e->code = numeric_code;
      e->matching_code_size = code.size();
    } else {
      e->code = code;
    }
    DLOG(INFO) << "add entry at pos " << pos;
    query_result[pos].push_back(e);
  }
}

// UserDictEntryIterator members

void UserDictEntryIterator::Add(an<DictEntry>&& entry) {
  cache_.push_back(std::move(entry));
}

void UserDictEntryIterator::SetEntries(DictEntryList&& entries) {
  cache_ = std::move(entries);
}

void UserDictEntryIterator::SortRange(size_t start, size_t count) {
  cache_.SortRange(start, count);
}

bool UserDictEntryIterator::SetIndex(size_t index) {
  if (index >= cache_.size())
    return false;
  index_ = index;
  return true;
}

void UserDictEntryIterator::AddFilter(DictEntryFilter filter) {
  DictEntryFilterBinder::AddFilter(filter);
  // the introduced filter could invalidate the current or even all the
  // remaining entries
  while (!exhausted() && !filter_(Peek())) {
    FindNextEntry();
  }
}

an<DictEntry> UserDictEntryIterator::Peek() {
  if (exhausted()) {
    return nullptr;
  }
  return cache_[index_];
}

bool UserDictEntryIterator::FindNextEntry() {
  if (exhausted()) {
    return false;
  }
  ++index_;
  return !exhausted();
}

bool UserDictEntryIterator::Next() {
  if (!FindNextEntry()) {
    return false;
  }
  while (filter_ && !filter_(Peek())) {
    if (!FindNextEntry()) {
      return false;
    }
  }
  return true;
}

// UserDictionary members

an<UserDictionary::CacheState> UserDictionary::GetCacheState(const an<Db>& db) {
  static std::mutex mutex;
  static std::unordered_map<Db*, weak<CacheState>> states;
  std::lock_guard<std::mutex> lock(mutex);
  for (auto it = states.begin(); it != states.end();) {
    if (it->second.expired())
      it = states.erase(it);
    else
      ++it;
  }
  if (!db)
    return New<CacheState>();
  auto& slot = states[db.get()];
  auto state = slot.lock();
  if (!state) {
    state = New<CacheState>();
    slot = state;
  }
  return state;
}

UserDictionary::UserDictionary(const string& name, an<Db> db)
    : name_(name),
      db_(db),
      cache_state_(GetCacheState(db)),
      tick_(cache_state_->tick),
      transaction_time_(cache_state_->transaction_time),
      cache_built_(cache_state_->cache_built),
      cache_built_tick_(cache_state_->cache_built_tick),
      cache_blob_(cache_state_->cache_blob),
      cache_(cache_state_->cache),
      pending_(cache_state_->pending) {}

UserDictionary::UserDictionary(const string& name, an<Db> db, const string& schema)
    : UserDictionary(name, db) { schema_ = schema; }

UserDictionary::UserDictionary(const string& name, an<Db> db,
    const string& schema, const int& delete_threshold,
    const bool& enable_filtering, const bool& forced_selection,
    const bool& single_selection, const bool& lower_case)
    : UserDictionary(name, db, schema) {
  delete_threshold_ = delete_threshold;
  enable_filtering_ = enable_filtering;
  forced_selection_ = forced_selection;
  single_selection_ = single_selection;
  lower_case_ = lower_case;
}

UserDictionary::~UserDictionary() {
  if (loaded()) {
    CommitPendingTransaction();
  }
}

void UserDictionary::Attach(const an<Table>& table, const an<Prism>& prism) {
  table_ = table;
  prism_ = prism;
}

bool UserDictionary::Load() {
  if (!db_)
    return false;
  if (!db_->loaded() && !db_->Open()) {
    // try to recover managed db in available work thread
    Deployer& deployer(Service::instance().deployer());
    auto task = DeploymentTask::Require("userdb_recovery_task");
    if (task && Is<Recoverable>(db_) && !deployer.IsWorking()) {
      deployer.ScheduleTask(an<DeploymentTask>(task->Create(db_)));
      deployer.StartWork();
    }
    return false;
  }
  if (!(FetchTickCount() || Initialize()))
    return false;
#if RIME_USER_DICT_CACHE_ENABLED
  if (!cache_built_)
    BuildCache();
#endif
  return true;
}

bool UserDictionary::loaded() const {
  return db_ && !db_->disabled() && db_->loaded();
}

bool UserDictionary::readonly() const {
  return db_ && db_->readonly();
}

// this is a one-pass scan for the user db which supports sequential access
// in alphabetical order (of syllables).
// each call to DfsLookup() searches for matching phrases at a given
// start position: current_pos.
// there may be multiple edges that start at current_pos, and ends at different
// positions after current_pos. on each edge, there can be multiple syllables
// the spelling on the edge maps to.
// in order to enable forward scaning and to avoid backdating, our strategy is:
// sort all those syllables from edges that starts at current_pos, so that
// the syllables are in the same alphabetical order as the user db's.
// this having been done by transposing the syllable graph into
// SyllableGraph::index.
// however, in the case of 'shsh' which could be the abbreviation of either
// 'sh(a) sh(i)' or 'sh(a) s(hi) h(ou)',
// we now have to give up the latter path in order to avoid backdating.

// update: 2013-06-25
// to fix the following issue, we have to reintroduce backdating in db scan:
// given aaa=A, b=B, ab=C, derive/^(aa)a$/$1/,
// the input 'aaab' can be either aaa'b=AB or aa'ab=AC.
// note that backdating works only for normal or fuzzy spellings, but not for
// abbreviations such as 'shsh' in the previous example.

void UserDictionary::DfsLookup(const SyllableGraph& syll_graph,
                               size_t current_pos,
                               const string& current_prefix,
                               DfsState* state) {
  auto index = syll_graph.indices.find(current_pos);
  if (index == syll_graph.indices.end()) {
    return;
  }
  DLOG(INFO) << "dfs lookup starts from " << current_pos;
  string prefix;
  for (const auto& spelling : index->second) {
    DLOG(INFO) << "prefix: '" << current_prefix << "'"
               << ", syll_id: " << spelling.first
               << ", num_spellings: " << spelling.second.size();
    state->code.push_back(spelling.first);
    BOOST_SCOPE_EXIT((&state)) {
      state->code.pop_back();
    }
    BOOST_SCOPE_EXIT_END
    if (!TranslateCodeToString(state->code, &prefix))
      continue;
    for (size_t i = 0; i < spelling.second.size(); ++i) {
      auto props = spelling.second[i];
      if (i > 0 && props->type >= kAbbreviation)
        continue;
      state->credibility.push_back(state->credibility.back() +
                                   props->credibility);
      size_t end_pos = props->end_pos;
      // 全碼匹配長度積分
      bool is_normal_spelling = props->type == kNormalSpelling;
      double delta_quality_len =
          (is_normal_spelling ? 1.0 : 0.0) * (end_pos - current_pos);
      state->quality_len.push_back(state->quality_len.back() +
                                   delta_quality_len);
      BOOST_SCOPE_EXIT((&state)) {
        state->credibility.pop_back();
        state->quality_len.pop_back();
      }
      BOOST_SCOPE_EXIT_END
      DLOG(INFO) << "edge: [" << current_pos << ", " << end_pos << ")";
      if (prefix != state->key) {  // 'a b c |d ' > 'a b c \tabracadabra'
        DLOG(INFO) << "forward scanning for '" << prefix << "'.";
        if (!state->ForwardScan(prefix))  // reached the end of db
          continue;
      }
      while (state->IsExactMatch(prefix)) {  // 'b |e ' vs. 'b e \tBe'
        DLOG(INFO) << "match found for '" << prefix << "'.";
        state->RecruitEntry(end_pos);
        if (!state->NextEntry())  // reached the end of db
          break;
      }
      auto next_index = syll_graph.indices.find(end_pos);
      if (next_index == syll_graph.indices.end()) {
        // reached the end of input, predict word if requested
        if (state->predict_word_from_depth != 0 &&
            state->depth() >= state->predict_word_from_depth) {
          while (state->IsPrefixMatch(prefix)) {
            DLOG(INFO) << "prefix match found for '" << prefix << "'.";
            if (syllabary_.empty()) {
              Syllabary syllabary;
              if (!table_->GetSyllabary(&syllabary)) {
                LOG(ERROR) << "failed to get syllabary for user dict: "
                           << name();
                break;
              }
              SyllableId syllable_id = 0;
              for (auto s = syllabary.begin(); s != syllabary.end(); ++s) {
                syllabary_[*s] = syllable_id++;
              }
            }
            state->RecruitEntry(end_pos, &syllabary_);
            if (!state->NextEntry())  // reached the end of db
              break;
          }
        }
      } else {
        // the caller can limit the number of syllables to look up
        if ((!state->depth_limit || state->depth() < state->depth_limit) &&
            state->IsPrefixMatch(prefix)) {  // 'b |e ' vs. 'b e f \tBefore'
          DfsLookup(syll_graph, end_pos, prefix, state);
        }
      }
    }
    if (!state->IsPrefixMatch(current_prefix))  // 'b |' vs. 'g o \tGo'
      return;
    // 'b |e ' vs. 'b y \tBy'
  }
}

// Build sorted cache from DB at load time.
bool UserDictionary::BuildCache() {
  cache_built_ = false;
  cache_.clear();
  cache_blob_.clear();
  auto accessor = db_->Query("");
  if (!accessor || (!accessor->Jump(" ") && !accessor->exhausted()))
    return false;
  struct CacheEntryRecord {
    size_t code_off;
    size_t code_len;
    size_t text_off;
    size_t text_len;
    double dee;
    int commits;
    TickCount tick;
  };
  vector<CacheEntryRecord> records;
  string key, value;
  while (accessor->GetNextRecord(&key, &value)) {
    size_t tab = key.find('\t');
    if (tab == string::npos)
      continue;
    UserDbValue v;
    if (!v.Unpack(value))
      continue;
    if (v.commits < 0)
      continue;
    CacheEntryRecord rec;
    rec.code_off = cache_blob_.size();
    rec.code_len = tab;
    cache_blob_.append(key.data(), tab);
    rec.text_off = cache_blob_.size();
    rec.text_len = key.size() - tab - 1;
    cache_blob_.append(key.data() + tab + 1, key.size() - tab - 1);
    rec.dee = v.dee;
    rec.commits = v.commits;
    rec.tick = v.tick;
    records.push_back(rec);
  }
  // views are only constructed after cache_blob_ is fully built, so they are
  // not invalidated by any further reallocation.
  cache_.reserve(records.size());
  std::string_view blob(cache_blob_);
  for (const auto& rec : records) {
    cache_.push_back({blob.substr(rec.code_off, rec.code_len),
                      blob.substr(rec.text_off, rec.text_len), rec.dee,
                      rec.commits, rec.tick});
  }
  sort(cache_.begin(), cache_.end(),
       [](const CacheEntry& a, const CacheEntry& b) {
         if (a.code != b.code)
           return a.code < b.code;
         return a.text < b.text;
       });
  auto transactional = As<Transactional>(db_);
  if (!transactional || !transactional->in_transaction())
    pending_.clear();
  cache_built_tick_ = tick_;
  cache_built_ = true;
  LOG(INFO) << "user dict cache rebuilt: " << cache_.size() << " entries, "
            << cache_blob_.size() << " bytes";
  return true;
}

bool UserDictionary::Reload() {
  if (!FetchTickCount())
    return false;
#if RIME_USER_DICT_CACHE_ENABLED
  return BuildCache();
#else
  return true;
#endif
}

bool UserDictionary::starts_with(std::string_view s,
                                 const string& prefix) const {
  return s.size() >= prefix.size() &&
         equal(prefix.begin(), prefix.end(), s.begin());
}

void UserDictionary::RecruitCacheEntry(const CacheEntry& entry,
                                       size_t end_pos,
                                       const Code& code,
                                       TickCount present_tick,
                                       double credibility,
                                       double quality_len,
                                       hash_map<int, DictEntryList>* result) {
  auto e = New<DictEntry>();
  e->text = entry.text;
  e->commit_count = entry.commits;
  e->code = code;
  double dee = entry.dee;
  if (entry.tick < present_tick)
    dee = algo::formula_d(0, (double)present_tick, dee, (double)entry.tick);
  double weight = algo::formula_p(0, (double)entry.commits / present_tick,
                                  (double)present_tick, dee);
  e->weight = log(weight > 0 ? weight : DBL_EPSILON) + credibility;
  e->quality_len = quality_len;
  (*result)[end_pos].push_back(e);
}

void UserDictionary::RecruitPredictiveEntry(
    const CacheEntry& entry,
    size_t end_pos,
    size_t matching_code_size,
    TickCount present_tick,
    double credibility,
    double quality_len,
    hash_map<int, DictEntryList>* result) {
  // Build numeric code from entry's string code
  vector<string> syllables = strings::split(std::string(entry.code), " ",
                                            strings::SplitBehavior::SkipToken);
  Code numeric_code;
  numeric_code.reserve(syllables.size());
  for (const auto& s : syllables) {
    auto found = syllabary_.find(s);
    if (found == syllabary_.end()) {
      LOG(ERROR) << "failed to recruit predictive entry '" << entry.text
                 << "', unrecognized syllable: " << s;
      return;
    }
    numeric_code.push_back(found->second);
  }

  // Recruit with the numeric code
  RecruitCacheEntry(entry, end_pos, numeric_code, present_tick, credibility,
                    quality_len, result);
  // Set matching_code_size for predictive entries
  (*result)[end_pos].back()->matching_code_size = matching_code_size;
}

// CacheLookup replaces DfsLookup when cache is available.
// Instead of ForwardScan (DB jump) for each prefix, it binary-searches
// the sorted cache_ array — O(log N) instead of O(DB_I/O) per prefix.
void UserDictionary::CacheLookup(const SyllableGraph& syll_graph,
                                 size_t current_pos,
                                 const string&,
                                 DfsState* state) {
  auto index = syll_graph.indices.find(current_pos);
  if (index == syll_graph.indices.end())
    return;
  string prefix;
  for (const auto& spelling : index->second) {
    state->code.push_back(spelling.first);
    if (!TranslateCodeToString(state->code, &prefix)) {
      state->code.pop_back();
      continue;
    }
    for (size_t i = 0; i < spelling.second.size(); ++i) {
      auto props = spelling.second[i];
      if (i > 0 && props->type >= kAbbreviation)
        continue;
      size_t end_pos = props->end_pos;
      state->credibility.push_back(state->credibility.back() +
                                   props->credibility);
      state->quality_len.push_back(
          state->quality_len.back() +
          (props->type == kNormalSpelling ? 1.0 : 0.0) *
              (end_pos - current_pos));

      // binary search in cache for prefix
      auto it = lower_bound(
          cache_.begin(), cache_.end(), prefix,
          [](const CacheEntry& e, const string& p) { return e.code < p; });

      // Helper lambda to reduce repeated parameters
      auto recruit = [&](const CacheEntry& entry) {
        RecruitCacheEntry(entry, end_pos, state->code, state->present_tick,
                          state->credibility.back(), state->quality_len.back(),
                          &state->query_result);
      };

      // collect exact-matching entries (code == prefix)
      hash_set<std::string_view> seen;
      if (!pending_.empty()) {
        // pending_ holds uncommitted writes; check each entry for overrides
        while (it != cache_.end() && it->code == prefix) {
          bool overridden = false;
          auto pit = pending_.find(prefix + '\t' + std::string(it->text));
          if (pit != pending_.end()) {
            const auto& p = pit->second;
            if (p.type == PendingUpdate::kDelete) {
              overridden = true;
            } else {
              // use updated entry from pending
              recruit({p.code, p.text, p.dee, p.commits, p.tick});
              seen.insert(p.text);
              overridden = true;
            }
          }
          if (!overridden) {
            recruit(*it);
            seen.insert(it->text);
          }
          ++it;
        }
      } else {
        // fast path: no uncommitted writes; cache_ is authoritative
        while (it != cache_.end() && it->code == prefix) {
          recruit(*it);
          ++it;
        }
      }
      // add new entries from pending_ that aren't in cache
      for (const auto& kv : pending_) {
        const auto& p = kv.second;
        if (p.code == prefix &&
            (p.type == PendingUpdate::kAdd ||
             p.type == PendingUpdate::kUpdate) &&
            seen.find(p.text) == seen.end()) {
          recruit({p.code, p.text, p.dee, p.commits, p.tick});
        }
      }

      // recurse if longer codes exist (match or pending)
      bool has_longer = (it != cache_.end() && starts_with(it->code, prefix));
      if (!has_longer) {
        for (const auto& kv : pending_) {
          const auto& p = kv.second;
          if (p.code != prefix && starts_with(p.code, prefix)) {
            has_longer = true;
            break;
          }
        }
      }
      auto next_index = syll_graph.indices.find(end_pos);
      if (has_longer && next_index != syll_graph.indices.end() &&
          (!state->depth_limit || state->depth() < state->depth_limit)) {
        CacheLookup(syll_graph, end_pos, prefix, state);
      }
      // predict word at end of input
      if (next_index == syll_graph.indices.end() &&
          state->predict_word_from_depth != 0 &&
          state->depth() >= state->predict_word_from_depth) {
        if (syllabary_.empty()) {
          Syllabary raw;
          if (!table_->GetSyllabary(&raw)) {
            LOG(ERROR) << "failed to get syllabary for user dict: " << name();
          } else {
            SyllableId sid = 0;
            for (auto s = raw.begin(); s != raw.end(); ++s) {
              syllabary_[*s] = sid++;
            }
          }
        }
        if (!syllabary_.empty()) {
          // Helper lambda for predictive entries
          auto recruit_pred = [&](const CacheEntry& entry) {
            RecruitPredictiveEntry(
                entry, end_pos, state->depth(), state->present_tick,
                state->credibility.back(), state->quality_len.back(),
                &state->query_result);
          };

          // predictive entries from cache (longer codes only)
          auto pred = lower_bound(
              cache_.begin(), cache_.end(), prefix,
              [](const CacheEntry& e, const string& p) { return e.code < p; });
          while (pred != cache_.end() && pred->code == prefix)
            ++pred;
          hash_set<std::string_view> seen_pred;
          if (!pending_.empty()) {
            // pending_ holds uncommitted writes; check each entry for overrides
            while (pred != cache_.end() && starts_with(pred->code, prefix)) {
              bool overridden = false;
              auto pit = pending_.find(std::string(pred->code) + '\t' +
                                       std::string(pred->text));
              if (pit != pending_.end()) {
                const auto& p = pit->second;
                if (p.type == PendingUpdate::kDelete) {
                  overridden = true;
                } else {
                  recruit_pred({p.code, p.text, p.dee, p.commits, p.tick});
                  seen_pred.insert(p.text);
                  overridden = true;
                }
              }
              if (!overridden) {
                recruit_pred(*pred);
                seen_pred.insert(pred->text);
              }
              ++pred;
            }
          } else {
            // fast path: no uncommitted writes; cache_ is authoritative
            while (pred != cache_.end() && starts_with(pred->code, prefix)) {
              recruit_pred(*pred);
              ++pred;
            }
          }
          // predictive entries from pending_ not yet in cache
          for (const auto& kv : pending_) {
            const auto& p = kv.second;
            if (p.code != prefix && starts_with(p.code, prefix) &&
                seen_pred.find(p.text) == seen_pred.end() &&
                p.type != PendingUpdate::kDelete) {
              recruit_pred({p.code, p.text, p.dee, p.commits, p.tick});
            }
          }
        }
      }

      state->credibility.pop_back();
      state->quality_len.pop_back();
    }
    state->code.pop_back();
  }
}

static an<UserDictEntryCollector> collect(
    hash_map<int, DictEntryList>* source) {
  auto result = New<UserDictEntryCollector>();
  for (auto& x : *source) {
    (*result)[x.first].SetEntries(std::move(x.second));
  }
  return result;
}

an<UserDictEntryCollector> UserDictionary::Lookup(
    const SyllableGraph& syll_graph,
    size_t start_pos,
    size_t depth_limit,
    size_t predict_word_from_depth,
    double initial_credibility) {
  if (!table_ || !prism_ || !loaded() ||
      start_pos >= syll_graph.interpreted_length)
    return nullptr;
  DfsState state;
  state.depth_limit = depth_limit;
  state.predict_word_from_depth = predict_word_from_depth;
  FetchTickCount();
  state.present_tick = tick_ + 1;
  state.credibility.push_back(initial_credibility);
  state.quality_len.push_back(0.0);
  string prefix;
#if RIME_USER_DICT_CACHE_ENABLED
  // Refresh when another UserDictionary instance changed the shared DB.
  if (!cache_built_ || cache_built_tick_ != tick_) {
    BuildCache();
  }
  if (cache_built_) {
    CacheLookup(syll_graph, start_pos, prefix, &state);
  } else {
    // CacheLookup does not need the DB accessor; only DfsLookup scans the DB.
    state.accessor = db_->Query("");
    state.accessor->Jump(" ");  // skip metadata
    DfsLookup(syll_graph, start_pos, prefix, &state);
  }
#else
  state.accessor = db_->Query("");
  state.accessor->Jump(" ");  // skip metadata
  DfsLookup(syll_graph, start_pos, prefix, &state);
#endif
  if (state.query_result.empty())
    return nullptr;
  // sort each group of homophones by weight
  for (auto& v : state.query_result) {
    auto& entries = v.second;
    entries.Sort();
    if (state.predict_word_from_depth) {
      if (!entries.empty() && entries.front()->IsPredictiveMatch()) {
        DLOG(INFO) << "front entry is predictive match: "
                   << entries.front()->text;
        auto found =
            std::find_if(entries.begin(), entries.end(),
                         [](const auto& e) { return e->IsExactMatch(); });
        if (found != entries.end()) {
          DLOG(INFO) << "rotating exact match entry to front: "
                     << (*found)->text;
          std::rotate(entries.begin(), found, found + 1);
        }
      }
    }
  }
  return collect(&state.query_result);
}

size_t UserDictionary::LookupWords(UserDictEntryIterator* result,
                                   const string& input,
                                   bool predictive,
                                   size_t limit,
                                   string* resume_key) {
  TickCount present_tick = tick_ + 1;
  size_t len = input.length();
  size_t start = result->cache_size();
  size_t count = 0;
  size_t exact_match_count = 0;
  const string kEnd = "\xff";
  string key;
  string value;
  string full_code;
  an<DbAccessor> accessor;
  auto& words = words_;

  if (input.length() == 1 &&
      boost::regex_match(name_, boost::regex("^sbf[mxd]|sbjm|sbzr|sbxh$"))) {
    for (int i = 0; i < 7; i++)
      words[i] = "";
  }

  const bool prefixed = boost::starts_with(input,
                                           "\x7f"
                                           "enc\x1f");

  if (boost::regex_match(name_, boost::regex("^sbjm|sbfx$"))) {
    if (len < 3) {
      accessor = db_->Query(input);
    } else if (prefixed) {
      if (boost::regex_match(name_, boost::regex("^sbfx$")) && len >= 8 &&
          string("qwrtsdfgzxcvbyphjklnm").find(input[7]) != string::npos) {
        if (len == 8)
          return 0;
        else if (len == 9 &&
                 boost::regex_match(name_, boost::regex("^sbfx$")) &&
                 string("qwrtsdfgzxcvbyphjklnm").find(input[7]) !=
                     string::npos &&
                 string("aeuio").find(input[8]) != string::npos)
          return 0;
      }
      accessor = db_->Query(input.substr(0, 8));
    } else {
      if (boost::regex_match(name_, boost::regex("^sbfx$")) && len >= 3 &&
          string("qwrtsdfgzxcvbyphjklnm").find(input[2]) != string::npos) {
        if (len == 3)
          return 0;
        else if (len == 4 &&
                 boost::regex_match(name_, boost::regex("^sbfx$")) &&
                 string("qwrtsdfgzxcvbyphjklnm").find(input[2]) !=
                     string::npos &&
                 string("aeuio").find(input[3]) != string::npos)
          return 0;
      }
      accessor = db_->Query(input.substr(0, 3));
    }
  } else if (boost::regex_match(name_, boost::regex("^sbzr|sbxh|sbf[md]$"))) {
    if (len < 4) {
      accessor = db_->Query(input);
    } else if (prefixed) {
      accessor = db_->Query(input.substr(0, 9));
    } else {
      accessor = db_->Query(input.substr(0, 4));
    }
  } else {
    accessor = db_->Query(input);
  }

  if (!accessor || accessor->exhausted()) {
    if (resume_key)
      *resume_key = kEnd;
    return 0;
  }
  if (resume_key && !resume_key->empty()) {
    if (!accessor->Jump(*resume_key) ||
        !accessor->GetNextRecord(&key, &value)) {
      *resume_key = kEnd;
      return 0;
    }
    DLOG(INFO) << "resume lookup after: " << key;
  }

  string last_key(key);
  an<DictEntry> e_holder = nullptr;
  while (accessor->GetNextRecord(&key, &value)) {
    DLOG(INFO) << "key : " << key << ", value: " << value;
    bool is_exact_match = (len < key.length() && key[len] == ' ');

    if (boost::regex_match(name_, boost::regex("^sbjm$")) &&
        (!prefixed && len >= 3 || prefixed && len >= 8) && enable_filtering_) {
      int l = prefixed ? 8 : 3;
      if ((!prefixed && len == 3 || prefixed && len == 8) &&
          string("qwrtsdfgzxcvbyphjklnm").find(key.substr(l + 2, 1)) !=
              string::npos &&
          boost::regex_match(key.substr(l - 3, 3),
                             boost::regex("^[qwrtsdfgzxcvbyphjklnm]{3}$"))) {
        continue;
      }
      // else if ((!prefixed && len >= 4 || prefixed && len >= 9)
      //	&& string("qwrtsdfgzxcvbyphjklnm").find(key.substr(l + 2, 1)) !=
      // string::npos
      //	&& !boost::regex_match(input.substr(l - 3, 4),
      // boost::regex("^[qwrtsdfgzxcvbyphjklnm]{4}$"))) { 	continue;
      //}
    }

    if (boost::regex_match(name_, boost::regex("^sbfx$")) &&
        (!prefixed && len >= 4 || prefixed && len >= 9) && enable_filtering_) {
      int l = prefixed ? 8 : 3;
      if (string("23789").find(input[l]) != string::npos &&
          string("QWRTSDFGZXCVBYPHJKLNM").find(key[l + 6]) != string::npos) {
        continue;
      } else if ((!prefixed && len >= 5 || prefixed && len >= 10) &&
                 string("23789").find(input[l]) == string::npos &&
                 string("QWRTSDFGZXCVBYPHJKLNM").find(key[l + 6]) !=
                     string::npos) {
        continue;
      }
    }

    if (!is_exact_match && prefixed && len > 8 &&
        boost::regex_match(name_, boost::regex("^sbjm|sbfx$"))) {
      string key_holder = key;
      if (boost::regex_match(name_, boost::regex("^sbfx$")) &&
          string("QWRTSDFGZXCVBYPHJKLNM").find(key[14]) != string::npos &&
          (string("QWRTSDFGZXCVBYPHJKLNM").find(input[8]) != string::npos))
        key_holder[10] = key[14];
      string input_holder = input;
      if (boost::regex_match(name_, boost::regex("^sbfx$")) &&
          string("23789").find(input_holder[8]) != string::npos) {
        switch (input_holder[8]) {
          case '2':
            input_holder[8] = 'a';
            break;
          case '3':
            input_holder[8] = 'e';
            break;
          case '7':
            input_holder[8] = 'u';
            break;
          case '8':
            input_holder[8] = 'i';
            break;
          case '9':
            input_holder[8] = 'o';
            break;
        }
      }
      string r1;
      if (len == 10 && boost::regex_match(name_, boost::regex("^sbjm$")) &&
          !single_selection_)
        r1 = input_holder.substr(8, 1);
      else if (len == 11 && boost::regex_match(name_, boost::regex("^sbfx$")) &&
               !single_selection_)
        r1 = input_holder.substr(8, 2);
      else
        r1 = input_holder.substr(8, len - 8);
      string r2;
      if (len == 10 && boost::regex_match(name_, boost::regex("^sbjm$")) &&
          !single_selection_)
        r2 = key_holder.substr(10, 1);
      else if (len == 11 && boost::regex_match(name_, boost::regex("^sbfx$")) &&
               !single_selection_)
        r2 = key_holder.substr(10, 2);
      else
        r2 = key_holder.substr(10, len - 8);
      if (string("qwrtsdfgzxcvbyphjklnm").find(r1[0]) == string::npos &&
          string("qwrtsdfgzxcvbyphjklnm").find(r2[0]) != string::npos &&
          boost::regex_match(name_, boost::regex("^sbjm$")) && lower_case_) {
        r2[0] = key_holder[13];
      }
      if (r1 == r2) {
        is_exact_match = true;
      } else {
        continue;
      }
    } else if (!is_exact_match && len > 3 &&
               boost::regex_match(name_, boost::regex("^sbjm|sbfx$"))) {
      string key_holder = key;
      if (boost::regex_match(name_, boost::regex("^sbfx$")) &&
          string("QWRTSDFGZXCVBYPHJKLNM").find(key[9]) != string::npos &&
          (string("QWRTSDFGZXCVBYPHJKLNM").find(input[3]) != string::npos))
        key_holder[5] = key[9];
      string input_holder = input;
      if (boost::regex_match(name_, boost::regex("^sbfx$")) &&
          string("23789").find(input_holder[3]) != string::npos) {
        switch (input_holder[3]) {
          case '2':
            input_holder[3] = 'a';
            break;
          case '3':
            input_holder[3] = 'e';
            break;
          case '7':
            input_holder[3] = 'u';
            break;
          case '8':
            input_holder[3] = 'i';
            break;
          case '9':
            input_holder[3] = 'o';
            break;
        }
      }
      string r1;
      if (len == 5 && boost::regex_match(name_, boost::regex("^sbjm$")) &&
          !single_selection_)
        r1 = input_holder.substr(3, 1);
      else if (len == 6 && boost::regex_match(name_, boost::regex("^sbfx$")) &&
               !single_selection_)
        r1 = input_holder.substr(3, 2);
      else
        r1 = input_holder.substr(3, len - 3);
      string r2;
      if (len == 5 && boost::regex_match(name_, boost::regex("^sbjm$")) &&
          !single_selection_)
        r2 = key_holder.substr(5, 1);
      else if (len == 6 && boost::regex_match(name_, boost::regex("^sbfx$")) &&
               !single_selection_)
        r2 = key_holder.substr(5, 2);
      else
        r2 = key_holder.substr(5, len - 3);
      if (string("qwrtsdfgzxcvbyphjklnm").find(r1[0]) == string::npos &&
          string("qwrtsdfgzxcvbyphjklnm").find(r2[0]) != string::npos &&
          boost::regex_match(name_, boost::regex("^sbjm$")) && lower_case_) {
        r2[0] = key_holder[8];
      }
      if (r1 == r2) {
        is_exact_match = true;
      } else {
        continue;
      }
    } else if (!is_exact_match && prefixed && len > 9 &&
               boost::regex_match(name_, boost::regex("^sbzr|sbxh|sbf[md]$"))) {
      string r1 =
          (len == 10 &&
           boost::regex_match(name_, boost::regex("^sbzr|sbxh|sbf[md]$")) &&
           !single_selection_)
              ? input.substr(9, 0)
              : input.substr(9, len - 9);
      string r2 =
          (len == 10 &&
           boost::regex_match(name_, boost::regex("^sbzr|sbxh|sbf[md]$")) &&
           !single_selection_)
              ? key.substr(11, 0)
              : key.substr(11, len - 9);
      if (r1 == r2) {
        is_exact_match = true;
      } else {
        continue;
      }
    } else if (!is_exact_match && len > 4 &&
               boost::regex_match(name_, boost::regex("^sbzr|sbxh|sbf[md]$"))) {
      string r1 =
          (len == 5 &&
           boost::regex_match(name_, boost::regex("^sbzr|sbxh|sbf[md]$")) &&
           !single_selection_)
              ? input.substr(4, 0)
              : input.substr(4, len - 4);
      string r2 =
          (len == 5 &&
           boost::regex_match(name_, boost::regex("^sbzr|sbxh|sbf[md]$")) &&
           !single_selection_)
              ? key.substr(6, 0)
              : key.substr(6, len - 4);
      if (r1 == r2) {
        is_exact_match = true;
      } else {
        continue;
      }
    }
    if (!is_exact_match && !predictive) {
      key = last_key;
      break;
    }
    last_key = key;
    auto e = CreateDictEntry(key, value, present_tick, 1.0, len, &full_code);
    if (!e)
      continue;
    e->custom_code = full_code;
    boost::trim_right(full_code);  // remove trailing space a user dict key has
    if (full_code.length() > len) {
      e->comment = "~" + full_code.substr(len);
      e->remaining_code_length = full_code.length() - len;
    }
    if (boost::regex_match(name_, boost::regex("^sbjm|sbfx$")) &&
        (len == 3 || (prefixed && len == 8))) {
      if (!e_holder) {
        e_holder = e;
      } else if (e_holder->weight < e->weight) {
        e_holder = e;
      }
      continue;
    } else if (boost::regex_match(name_,
                                  boost::regex("^sbjm|sbzr|sbxh|sbf[mxd]$")) &&
               (!prefixed && len == 4 || (prefixed && len == 9))) {
      int l = len == 4 ? 3 : 8;
      if (e->text == string(words[0]) &&
          !boost::regex_match(name_, boost::regex("^sbfx$")))
        continue;
      else if (boost::regex_match(name_,
                                  boost::regex("^sbjm|sbzr|sbxh|sbf[mxd]$")) &&
               !single_selection_ &&
               string("23789").find(input[l]) == string::npos) {
        if (prefixed && len == 9 && delete_threshold_ > 0) {
          if (!DeleteEntry(e))
            result->Add(std::move(e));
          else
            continue;
        } else
          result->Add(std::move(e));
      } else {
        if (!e_holder) {
          e_holder = e;
        } else if (e_holder->weight < e->weight) {
          e_holder = e;
        }
        continue;
      }
    } else if (boost::regex_match(name_,
                                  boost::regex("^sbjm|sbzr|sbxh|sbf[mxd]$")) &&
               (!prefixed && len == 5 || (prefixed && len == 10))) {
      if (boost::regex_match(name_, boost::regex("^sbfx$"))) {
        if (e->text == string(words[0]))
          continue;
        if (!single_selection_) {
          if (prefixed && len == 10 && delete_threshold_ > 0) {
            if (!DeleteEntry(e))
              result->Add(std::move(e));
            else
              continue;
          } else
            result->Add(std::move(e));
        } else {
          if (!e_holder) {
            e_holder = e;
          } else if (e_holder->weight < e->weight) {
            e_holder = e;
          }
          continue;
        }
      } else if (boost::regex_match(name_,
                                    boost::regex("^sbjm|sbzr|sbxh|sbf[md]$")) &&
                 !single_selection_) {
        int i = 0;
        int j = (len == 5) ? 4 : 9;
        switch (input[j]) {
          case 'a':
            i = 2;
            break;
          case 'e':
            i = 3;
            break;
          case 'u':
            i = 4;
            break;
          case 'i':
            i = 5;
            break;
          case 'o':
            i = 6;
            break;
        }
        if (i == 0 || words[i] == string(""))
          return 0;
        if (e->text != string(words[i]))
          continue;
        else {
          result->Add(std::move(e));
          return 1;
        }
      } else {
        int i;
        for (i = 0; i < 2; i++) {
          if (e->text == string(words[i]))
            break;
        }
        if (i < 2)
          continue;

        if (!e_holder) {
          e_holder = e;
        } else if (e_holder->weight < e->weight) {
          e_holder = e;
        }
        continue;
      }
    } else if (boost::regex_match(name_,
                                  boost::regex("^sbjm|sbzr|sbxh|sbf[mxd]$")) &&
               (!prefixed && len == 6 || (prefixed && len == 11))) {
      if (boost::regex_match(name_, boost::regex("^sbfx$"))) {
        if (!single_selection_) {
          int i = 0;
          int j = (len == 6) ? 5 : 10;
          switch (input[j]) {
            case 'a':
              i = 2;
              break;
            case 'e':
              i = 3;
              break;
            case 'u':
              i = 4;
              break;
            case 'i':
              i = 5;
              break;
            case 'o':
              i = 6;
              break;
          }
          if (i == 0 || words[i] == string(""))
            return 0;
          if (e->text != string(words[i]))
            continue;
          else {
            result->Add(std::move(e));
            return 1;
          }
        } else {
          int l = len == 6 ? 3 : 8;
          if (boost::regex_match(name_, boost::regex("^sbfx$")) &&
              string("aeuio").find(input[l]) != string::npos &&
              last_key[l + 3] == ' ')
            continue;
          int i;
          for (i = 0; i < 2; i++) {
            if (e->text == string(words[i]))
              break;
          }
          if (i < 2)
            continue;

          if (!e_holder) {
            e_holder = e;
          } else if (e_holder->weight < e->weight) {
            e_holder = e;
          }
          continue;
        }
      } else {
        int i;
        int j = 2;
        if (forced_selection_ && !single_selection_)
          j += 5;
        for (i = 0; i < j; i++) {
          if (e->text == string(words[i]))
            break;
        }
        if (i < j)
          continue;
        result->Add(std::move(e));
      }
    } else if (boost::regex_match(name_, boost::regex("^sbfx$")) &&
               (len == 7 || (prefixed && len == 12))) {
      int i;
      int j = 2;
      if (forced_selection_ && !single_selection_)
        j += 5;
      for (i = 0; i < j; i++) {
        if (e->text == string(words[i]))
          break;
      }
      if (i < j)
        continue;
      result->Add(std::move(e));
    } else {
      if (prefixed && delete_threshold_ > 0) {
        if (!DeleteEntry(e))
          result->Add(std::move(e));
        else
          continue;
      } else
        result->Add(std::move(e));
    }

    ++count;
    if (is_exact_match)
      ++exact_match_count;
    else if (limit && count >= limit)
      break;
  }
  if (e_holder && result->cache_size() < 1) {  // found one most used entry
    ++count;
    ++exact_match_count;
    if (boost::regex_match(name_, boost::regex("^sbfx$"))) {
      if (!prefixed && len == 4 || (prefixed && len == 9))
        words[0] = e_holder->text.c_str();
      else if (!prefixed && len == 5 || (prefixed && len == 10))
        words[1] = e_holder->text.c_str();
      else if (!prefixed && len == 6 || (prefixed && len == 11))
        words[2] = e_holder->text.c_str();
    } else {
      if (!prefixed && len == 3 || (prefixed && len == 8))
        words[0] = e_holder->text.c_str();
      else if (!prefixed && len == 4 || (prefixed && len == 9))
        words[1] = e_holder->text.c_str();
      else if (!prefixed && len == 5 || (prefixed && len == 10))
        words[2] = e_holder->text.c_str();
    }
    result->Add(std::move(e_holder));
  }
  if (exact_match_count > 0) {
    result->SortRange(start, exact_match_count);
  }
  if (boost::regex_match(name_, boost::regex("^sbzr|sbxh|sbjm|sbf[md]$")) &&
      prefixed && len == 9 && result->cache_size() > 0 && !single_selection_) {
    int i = 1;
    while (i < 7 && !words[i].empty()) {
      result->Next();
      i++;
    }
    if (i < 7 && result->cache_size() >= i) {
      while (i < 7) {
        auto en = result->Peek();
        if (!en)
          break;
        for (int j = 1; j <= i; j++) {
          if (words[j] == en->text) {
            result->Next();
            en = result->Peek();
            if (!en)
              break;
            continue;
          }
        }
        if (en)
          words[i] = en->text.c_str();
        else
          break;
        result->Next();
        i++;
      }
      while (i < 7) {
        words[i] = "";
        i++;
      }
    }
    result->SetIndex(0);
  } else if (boost::regex_match(name_,
                                boost::regex("^sbzr|sbxh|sbjm|sbf[md]$")) &&
             len == 4 && result->cache_size() > 0 && !single_selection_) {
    int i = 1;
    while (i < 7) {
      auto en = result->Peek();
      if (!en)
        break;
      words[i] = en->text.c_str();
      result->Next();
      i++;
    }
    while (i < 7) {
      words[i] = "";
      i++;
    }
    result->SetIndex(0);
  } else if (boost::regex_match(name_, boost::regex("^sbfx$")) && prefixed &&
             len == 10 && result->cache_size() > 0 && !single_selection_) {
    int i = 1;
    while (i < 7 && !words[i].empty()) {
      result->Next();
      i++;
    }
    if (i < 7 && result->cache_size() >= i) {
      while (i < 7) {
        auto en = result->Peek();
        if (!en)
          break;
        for (int j = 1; j <= i; j++) {
          if (words[j] == en->text) {
            result->Next();
            en = result->Peek();
            if (!en)
              break;
            continue;
          }
        }
        if (en)
          words[i] = en->text.c_str();
        else
          break;
        result->Next();
        i++;
      }
      while (i < 7) {
        words[i] = "";
        i++;
      }
    }
    result->SetIndex(0);
  } else if (boost::regex_match(name_, boost::regex("^sbfx$")) && len == 5 &&
             result->cache_size() > 0 && !single_selection_) {
    int i = 1;
    while (i < 7) {
      auto en = result->Peek();
      if (!en)
        break;
      words[i] = en->text.c_str();
      result->Next();
      i++;
    }
    while (i < 7) {
      words[i] = "";
      i++;
    }
    result->SetIndex(0);
  }
  if (resume_key) {
    *resume_key = key;
    DLOG(INFO) << "resume key reset to: " << *resume_key;
  }
  return count;
}

bool UserDictionary::UpdateEntry(const DictEntry& entry, int commits) {
  return UpdateEntry(entry, commits, "");
}

bool UserDictionary::UpdateEntry(const DictEntry& entry,
                                 int commits,
                                 const string& new_entry_prefix) {
  string code_str(entry.custom_code);
  if (code_str.empty()) {
    if (!TranslateCodeToString(entry.code, &code_str))
      return false;
  } else if (code_str.back() != ' ') {
    code_str += ' ';
  }
  if (entry.comment == "sbxlm_fixed_entry")
    return false;
  string key(code_str + '\t' + entry.text);
#if RIME_USER_DICT_CACHE_ENABLED
  string code_key(code_str);
#endif
  string value;
  UserDbValue v;
  TickCount previous_tick = tick_;
  bool existed = db_->Fetch(key, &value);
#if RIME_USER_DICT_CACHE_ENABLED
  auto pending = pending_.find(key);
  if (pending != pending_.end()) {
    const auto& p = pending->second;
    v.dee = p.dee;
    v.commits = p.commits;
    v.tick = p.tick;
    existed = true;
  } else
#endif
      if (existed) {
    v.Unpack(value);
  }
  if (existed) {
    if (v.tick > tick_) {
      v.tick = tick_;  // fix abnormal timestamp
    }
    if (v.commits < 0)
      v.commits = -v.commits;
    else if (!new_entry_prefix.empty())  // April 12, 2021, not increase commits
                                         // of existing entries
      return false;
  } else if (!new_entry_prefix.empty()) {
    key.insert(0, new_entry_prefix);
#if RIME_USER_DICT_CACHE_ENABLED
    code_key = key.substr(0, key.find('\t'));
#endif
  }
  // Every update changes the stored value, including dee-only updates.
  bool advance_tick = true;
  if (advance_tick)
    ++tick_;
  if (commits > 0) {
    if (v.commits < 0)
      v.commits = -v.commits;  // revive a deleted item
    if (v.commits < 888)
      v.commits = 888;
    else
      v.commits += commits;
    v.dee = algo::formula_d(commits, (double)tick_, v.dee, (double)v.tick);
  } else if (commits == 0) {
    const double k = 0.1;
    v.dee = algo::formula_d(k, (double)tick_, v.dee, (double)v.tick);
  } else if (commits < 0) {  // mark as deleted
    v.commits = (std::min)(-1, -v.commits);
    v.dee = algo::formula_d(0.0, (double)tick_, v.dee, (double)v.tick);
  }
  v.tick = tick_;
  if (!db_->Update(key, v.Pack())) {
    tick_ = previous_tick;
    return false;
  }
  if (advance_tick && !db_->MetaUpdate("/tick", std::to_string(tick_))) {
    tick_ = previous_tick;
    cache_built_ = false;
    return false;
  }

#if RIME_USER_DICT_CACHE_ENABLED
  // track change in pending_ for cache consistency
  PendingUpdate pu;
  pu.code = code_key;
  pu.text = entry.text;
  pu.dee = v.dee;
  pu.commits = v.commits;
  pu.tick = v.tick;
  if (v.commits < 0) {
    pu.type = PendingUpdate::kDelete;
  } else if (!existed) {
    pu.type = PendingUpdate::kAdd;
  } else {
    pu.type = PendingUpdate::kUpdate;
  }
  // replace any existing pending update for the same key
  auto it = pending_.find(pu.code + '\t' + pu.text);
  if (it != pending_.end()) {
    it->second = pu;
  } else {
    pending_[pu.code + '\t' + pu.text] = pu;
  }
  // periodically rebuild cache if pending_ grows too large
  auto transactional = As<Transactional>(db_);
  if (pending_.size() > 1000 &&
      (!transactional || !transactional->in_transaction()))
    BuildCache();
  else if (cache_built_)
    cache_built_tick_ = tick_;
#endif
  return true;
}

bool UserDictionary::DeleteEntry(an<DictEntry> entry) {
  if (!entry || !loaded() || readonly() || delete_threshold_ <= 0)
    return false;
  string code_str(entry->custom_code);
  if (code_str.empty() && !TranslateCodeToString(entry->code, &code_str))
    return false;
  if (!code_str.empty() && code_str.back() != ' ') code_str += ' ';
  string value;
  UserDbValue v;
  if (!db_->Fetch(code_str + '\t' + entry->text, &value) || !v.Unpack(value))
    return false;
  if (tick_ < v.tick || tick_ - v.tick < static_cast<TickCount>(delete_threshold_))
    return false;
  return UpdateEntry(*entry, -1);
}

bool UserDictionary::UpdateTickCount(TickCount increment) {
  try {
    TickCount next_tick = tick_ + increment;
    if (!db_->MetaUpdate("/tick", std::to_string(next_tick)))
      return false;
    tick_ = next_tick;
    if (cache_built_)
      cache_built_tick_ = tick_;
    return true;
  } catch (...) {
    return false;
  }
}

bool UserDictionary::Initialize() {
  return db_->MetaUpdate("/tick", "0");
}

bool UserDictionary::FetchTickCount() {
  auto transactional = As<Transactional>(db_);
  if (transactional && transactional->in_transaction())
    return true;
  string value;
  try {
    // an earlier version mistakenly wrote tick count into an empty key
    if (!db_->MetaFetch("/tick", &value) && !db_->Fetch("", &value))
      return false;
    tick_ = std::stoul(value);
    return true;
  } catch (...) {
    // tick_ = 0;
    return false;
  }
}

bool UserDictionary::NewTransaction() {
  auto db = As<Transactional>(db_);
  if (!db)
    return false;
  CommitPendingTransaction();
  transaction_time_ = time(NULL);
  return db->BeginTransaction();
}

bool UserDictionary::RevertRecentTransaction() {
  auto db = As<Transactional>(db_);
  if (!db || !db->in_transaction())
    return false;
  if (time(NULL) - transaction_time_ > 3 /*seconds*/)
    return false;
  if (!db->AbortTransaction())
    return false;
  // DB was rolled back; pending_ and cache_ are now inconsistent
  pending_.clear();
#if RIME_USER_DICT_CACHE_ENABLED
  cache_built_ = false;
#endif
  FetchTickCount();
  return true;
}

bool UserDictionary::CommitPendingTransaction() {
  auto db = As<Transactional>(db_);
  if (db && db->in_transaction()) {
    bool committed = db->CommitTransaction();
    if (!committed && !db->in_transaction()) {
      pending_.clear();
      cache_built_ = false;
      FetchTickCount();
    }
    return committed;
  }
  return false;
}

bool UserDictionary::TranslateCodeToString(const Code& code, string* result) {
  if (!table_ || !result)
    return false;
  result->clear();
  for (const SyllableId& syllable_id : code) {
    string spelling = rev_syllabary_.count(syllable_id)
                          ? rev_syllabary_[syllable_id]
                          : (rev_syllabary_[syllable_id] =
                                 table_->GetSyllableById(syllable_id));
    if (spelling.empty()) {
      LOG(ERROR) << "Error translating syllable_id '" << syllable_id << "'.";
      result->clear();
      return false;
    }
    *result += spelling;
    *result += ' ';
  }
  return true;
}

// Corresponds to log2(1/T)*200*ln(2) ticks.
constexpr double kDiscardThreshold = 1e-200;

an<DictEntry> UserDictionary::CreateDictEntry(const string& key,
                                              const string& value,
                                              TickCount present_tick,
                                              double credibility,
                                              double quality_len,
                                              string* full_code) {
  an<DictEntry> e;
  size_t separator_pos = key.find('\t');
  if (separator_pos == string::npos)
    return e;
  UserDbValue v;
  if (!v.Unpack(value))
    return e;
  if (v.commits < 0)  // deleted entry
    return e;
  if (v.tick < present_tick)
    v.dee = algo::formula_d(0, (double)present_tick, v.dee, (double)v.tick);
  // tick==0: table/stabledb phrases (custom_phrase.txt etc.) never entered
  // userdb decay. Discard only aged user-history entries.
  if (v.tick != 0 && v.dee <= kDiscardThreshold)
    return e;
  // create!
  e = New<DictEntry>();
  e->text = key.substr(separator_pos + 1);
  e->commit_count = v.commits;
  // TODO: argument s not defined...
  double weight = algo::formula_p(0, (double)v.commits / present_tick,
                                  (double)present_tick, v.dee);
  e->weight = log(weight > 0 ? weight : DBL_EPSILON) + credibility;
  e->quality_len = quality_len;
  if (full_code) {
    *full_code = key.substr(0, separator_pos);
  }
  DLOG(INFO) << "text = '" << e->text << "', code_len = " << e->code.size()
             << ", weight = " << e->weight
             << ", quality_len = " << e->quality_len
             << ", commit_count = " << e->commit_count
             << ", present_tick = " << present_tick;
  return e;
}

// UserDictionaryComponent members

UserDictionaryComponent::UserDictionaryComponent() {}

UserDictionary* UserDictionaryComponent::Create(const string& dict_name,
                                                const string& db_class,
                                                const string& schema) {
  auto db = db_pool_[dict_name].lock();
  if (!db) {
    auto component = Db::Require(db_class);
    if (!component) {
      LOG(ERROR) << "undefined db class '" << db_class << "'.";
      return NULL;
    }
    db.reset(component->Create(dict_name));
    db_pool_[dict_name] = db;
  }
  return new UserDictionary(dict_name, db, schema);
}

UserDictionary* UserDictionaryComponent::Create(const Ticket& ticket) {
  if (!ticket.schema)
    return NULL;
  Config* config = ticket.schema->config();
  bool enable_user_dict = true;
  config->GetBool(ticket.name_space + "/enable_user_dict", &enable_user_dict);
  if (!enable_user_dict)
    return NULL;
  string dict_name;
  if (config->GetString(ticket.name_space + "/user_dict", &dict_name)) {
    // user specified name
  } else if (config->GetString(ticket.name_space + "/dictionary", &dict_name)) {
    // {dictionary: luna_pinyin.extra} implies {user_dict: luna_pinyin}
    dict_name = Language::get_language_component(dict_name);
  } else {
    LOG(ERROR) << ticket.name_space << "/dictionary not specified in schema '"
               << ticket.schema->schema_id() << "'.";
    return NULL;
  }
  string db_class("userdb");
  if (config->GetString(ticket.name_space + "/db_class", &db_class)) {
    // user specified db class
  }
  // obtain userdb object
  auto db = db_pool_[dict_name].lock();
  if (!db) {
    auto component = Db::Require(db_class);
    if (!component) {
      LOG(ERROR) << "undefined db class '" << db_class << "'.";
      return NULL;
    }
    db.reset(component->Create(dict_name));
    db_pool_[dict_name] = db;
  }

  int delete_threshold = 1000;
  config->GetInt(ticket.name_space + "/delete_threshold", &delete_threshold);
  if (delete_threshold < 0)
    delete_threshold = 0;
  bool enable_filtering = false;
  config->GetBool(ticket.name_space + "/enable_filtering", &enable_filtering);
  bool forced_selection = true;
  config->GetBool(ticket.name_space + "/forced_selection", &forced_selection);
  bool single_selection = false;
  config->GetBool(ticket.name_space + "/single_selection", &single_selection);
  bool lower_case = false;
  config->GetBool(ticket.name_space + "/lower_case", &lower_case);

  return new UserDictionary(dict_name, db, ticket.schema->schema_id(),
                            delete_threshold, enable_filtering,
                            forced_selection, single_selection, lower_case);
}
}  // namespace rime
