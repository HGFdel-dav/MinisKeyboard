#!/usr/bin/env python3
"""Execute actual migrated Context condition methods with a tiny host harness.

Only Context's dependent storage/menu are fake. This is Linux host C++, NOT an
iOS build or real Rime/keyboard execution. STL bounds assertions stay enabled.
"""
from pathlib import Path
import shutil,subprocess,tempfile,json,sys
P=Path(__file__).resolve().parents[1]
source=P/'vendor/rime-sbxlm-1.18/src/rime/context.cc'
text=source.read_text();a=text.index('// Custom selection conditions');b=text.index('an<Candidate> Context::GetSelectedCandidate',a)
methods=text[a:b]
functions=['HasMore','MorePage','IsFirst','IsSecond','IsThird','IsFourth','IsFifth','IsSixth',
 'IsSelect','OkSy','OkSys','OkSyxs','OkSsy','OkSssy','OkSsss','OkFirst','OkSecond','OkThird','OkFourth','OkFifth','FourthDigit']
headers='''#include <string>
#include <vector>
#include <memory>
#include <cassert>
#include <cstddef>
using std::string;
struct Menu {size_t count=6;size_t candidate_count()const{return count;}};
struct Segment {size_t start=0,end=0,length=0;std::shared_ptr<Menu> menu;};
using Composition=std::vector<Segment>;
class Context {public:Composition composition_;string input_;size_t caret_pos_=0;
bool get_option(const string&)const{return false;}
int CountLength()const;int CountLength2()const;
'''+''.join('bool '+f+'()const;\n' for f in functions)+'};\n'
main='''int main(){
 Context c;
 auto rejects=[&](){
'''+''.join(' assert(!c.'+f+'());\n' for f in functions if f!='MorePage')+'''
 assert(c.CountLength()==0);assert(c.CountLength2()==0);
 };
 rejects();
 c.composition_.push_back({0,1,1,std::make_shared<Menu>()});rejects();
 c.input_="b";c.caret_pos_=0;assert(!c.IsFirst());assert(!c.IsSelect());
 c.caret_pos_=1;assert(c.IsFirst());assert(c.OkFirst());
 c.input_="bcd";c.caret_pos_=3;c.composition_.back()={0,3,3,std::make_shared<Menu>()};assert(c.OkThird());
 c.input_="bbb1obca";c.caret_pos_=8;c.composition_.back()={4,8,4,std::make_shared<Menu>()};assert(c.OkFourth());
 c.input_="bbbabbc1";c.caret_pos_=8;c.composition_.back()={4,8,4,std::make_shared<Menu>()};assert(!c.OkFourth());
 c.input_="b";c.caret_pos_=2;c.composition_.back()={0,1,1,std::make_shared<Menu>()};rejects();
 c.caret_pos_=1;c.composition_.back()={2,3,1,std::make_shared<Menu>()};rejects();
 c.composition_.back()={0,99,99,std::make_shared<Menu>()};rejects();
 c.composition_.back()={0,1,99,std::make_shared<Menu>()};rejects();
 c.composition_.back()={1,0,1,std::make_shared<Menu>()};rejects();
 c.input_=string(1,static_cast<char>(255));c.composition_.back()={0,1,1,{}};
 assert(!c.IsFirst());assert(!c.OkFirst());
 return 0;
}
'''
compiler=shutil.which('clang++') or shutil.which('c++')
if not compiler:print('HOST_CXX_MISSING');sys.exit(2)
with tempfile.TemporaryDirectory() as temp:
 root=Path(temp);src=root/'conditions.cpp';exe=root/'host'
 src.write_text(headers+methods+main)
 cmd=[compiler,'-std=c++17','-D_GLIBCXX_ASSERTIONS=1','-O0',str(src),'-o',str(exe)]
 p=subprocess.run(cmd,capture_output=True,text=True)
 if p.returncode:print(p.stderr);sys.exit(1)
 p=subprocess.run([str(exe)],capture_output=True,text=True)
 print(p.stdout,p.stderr)
 print(json.dumps({'status':'HOST_EXTRACTED_CONDITIONS_PASS' if p.returncode==0 else 'FAIL',
  'actual_methods':len(functions)+2,'real_rime':False,'ios_compiled':False,'exit':p.returncode}))
 sys.exit(0 if p.returncode==0 else 1)
