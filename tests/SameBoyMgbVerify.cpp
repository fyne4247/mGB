#include <algorithm>
#include <array>
#include <cmath>
#include <cstdio>
#include <iostream>
#include <initializer_list>
#include <fstream>
#include <stdexcept>
#include <string>
#ifdef __cplusplus
extern "C" {
#endif
#include "gb.h"
#include "memory.h"
#ifdef __cplusplus
}
#endif

extern "C" {
#include "generated/bootroms/cgb_boot_fast.h"
#include "generated/bootroms/dmg_boot.h"
}
static bool dmg_model=false;
static void bootload(GB_gameboy_t*g,GB_boot_rom_t){
 if(dmg_model) GB_load_boot_rom_from_buffer(g,dmg_boot,dmg_boot_len);
 else GB_load_boot_rom_from_buffer(g,cgb_boot_fast,cgb_boot_fast_len);
}
static double sample_energy=0, sample_sum=0, sample_squares=0;
static int sample_min=0, sample_max=0; static unsigned samples=0;
static uint32_t rgb(GB_gameboy_t*,uint8_t r,uint8_t g,uint8_t b){return 0xFF000000u|(uint32_t(b)<<16)|(uint32_t(g)<<8)|r;}
static void vblank(GB_gameboy_t*,GB_vblank_type_t) {}
static void audio(GB_gameboy_t *, GB_sample_t *s) {
 int l=s->left, r=s->right;
 sample_energy += std::abs(l)+std::abs(r);
 sample_sum += l+r; sample_squares += double(l)*l+double(r)*r;
 sample_min=std::min(sample_min,std::min(l,r)); sample_max=std::max(sample_max,std::max(l,r));
 samples += 2;
}
static void run(GB_gameboy_t*g,uint64_t t){while(t){auto n=GB_run(g);t=n>=t?0:t-n;}}
static void byte(GB_gameboy_t*g,uint8_t b){for(int i=7;i>=0;i--)GB_serial_set_data_bit(g,(b>>i)&1);run(g,3907);}
static void midi(GB_gameboy_t*g,uint8_t s,uint8_t a,uint8_t b){byte(g,s);byte(g,a);byte(g,b);}
static void resetAudioMeasure(){sample_energy=0;sample_sum=sample_squares=0;sample_min=sample_max=0;samples=0;}
static double audioAcRms(){double mean=samples?sample_sum/samples:0;return samples?std::sqrt(std::max(0.0,sample_squares/samples-mean*mean)):0;}
static double channelFrequencyHz(GB_gameboy_t *g,unsigned channel){
 static const uint8_t lowRegs[]={0x13,0x18,0x1D};
 static const uint8_t highRegs[]={0x14,0x19,0x1E};
 if(channel>2)throw std::runtime_error("frequency register query requires channel 1..3");
 size_t size=0;uint16_t bank=0;auto *io=static_cast<uint8_t*>(GB_get_direct_access(g,GB_DIRECT_ACCESS_IO,&size,&bank));
 if(size<=highRegs[channel])throw std::runtime_error("SameBoy IO register view is too small");
 unsigned raw=((io[highRegs[channel]]&7U)<<8)|io[lowRegs[channel]];
 if(raw>=2048)throw std::runtime_error("invalid Game Boy frequency register value");
 return (channel==2?65536.0:131072.0)/(2048.0-raw);
}
static std::array<uint8_t,16> expectedDiagnosticSlot(unsigned slot) {
 std::array<uint8_t,16> out{};
 const unsigned width=(slot%32)+1, amplitude=slot<32?15:8;
 for(unsigned i=0;i<16;i++) {
  unsigned even=i*2, odd=even+1;
  out[i]=uint8_t(((even<width?amplitude:0)<<4)|(odd<width?amplitude:0));
 }
 out[15]=uint8_t(slot);
 return out;
}
static std::array<uint8_t,16> waveRam(GB_gameboy_t *g) {
 GB_write_memory(g,0xFF1A,0); // stop wave playback so Wave RAM reads are stable
 std::array<uint8_t,16> out{};
 for(unsigned i=0;i<16;i++) out[i]=GB_safe_read_memory(g,0xFF30+i);
 return out;
}
using WaveBank = std::array<std::array<uint8_t,16>,64>;
static const WaveBank *activeWaveBank=nullptr;
static void selectDiagnosticSlot(GB_gameboy_t *g,unsigned slot) {
 const unsigned value=slot==63?127:slot*2;
 midi(g,0xB2,1,uint8_t(value));
 run(g,100000); // allow serial receive, parser and wav reload to finish
}
static void checkDiagnosticBank(GB_gameboy_t *g) {
 std::array<std::array<uint8_t,16>,64> expected{};
 for(unsigned slot=0;slot<64;slot++) expected[slot]=expectedDiagnosticSlot(slot);
 for(unsigned a=0;a<64;a++) for(unsigned b=0;b<a;b++)
  if(expected[a]==expected[b]) throw std::runtime_error("diagnostic generator expectation is not unique");

 // Verify every address, including the high bank and its 0x03 high address byte.
 for(unsigned slot=0;slot<64;slot++) {
  selectDiagnosticSlot(g,slot);
  auto actual=waveRam(g);
  if(actual!=expected[slot]) throw std::runtime_error("CC1 diagnostic Wave RAM mismatch at slot "+std::to_string(slot));

  // The normal note-on path does not retrigger wave hardware after NR30 is
  // disabled for a stable read; trigger the selected cycle at an audible pitch.
  GB_write_memory(g,0xFF24,0x77);GB_write_memory(g,0xFF25,0x44);
  GB_write_memory(g,0xFF1A,0x80);GB_write_memory(g,0xFF1C,0x20);
  GB_write_memory(g,0xFF1D,0x00);GB_write_memory(g,0xFF1E,0x84);
  sample_energy=0;sample_sum=sample_squares=0;sample_min=sample_max=0;samples=0;run(g,500000);
  auto active=GB_safe_read_memory(g,0xFF26)&0x04;
  double mean=samples?sample_sum/samples:0;
  double acRms=samples?std::sqrt(std::max(0.0,sample_squares/samples-mean*mean)):0;
  std::cout<<"diagnostic_slot="<<slot<<" ac_rms="<<acRms<<" range="<<(sample_max-sample_min)<<"\n";
  if(!samples || acRms<1.0 || sample_max<=sample_min || !active)
   throw std::runtime_error("diagnostic slot did not produce wave-channel audio at slot "+std::to_string(slot));
  GB_write_memory(g,0xFF1A,0x00);run(g,500000);
 }

 // Explicitly exercise repeated choices and the 63 -> 0 bank boundary.
 for(unsigned slot:{0,63,0,63,63,0}) {
  selectDiagnosticSlot(g,slot);
  if(waveRam(g)!=expected[slot])
   throw std::runtime_error("repeated or boundary selection mismatch at slot "+std::to_string(slot));
 }
 std::cout<<"PASS: all 64 diagnostic slots are distinct, correctly selected, and audible; repeated and 63->0 transitions pass\n";
}
static void setKeys(GB_gameboy_t *g,std::initializer_list<GB_key_t> keys,bool down) {
 for(auto k:keys) GB_set_key_state(g,k,down);
}
static void releaseKeys(GB_gameboy_t *g,std::initializer_list<GB_key_t> keys) {
 setKeys(g,keys,false);run(g,200000);
}
static void tapKey(GB_gameboy_t *g,GB_key_t key) {
 GB_set_key_state(g,key,true);run(g,200000);
 GB_set_key_state(g,key,false);run(g,200000);
}
static void tapChord(GB_gameboy_t *g,std::initializer_list<GB_key_t> keys) {
 bool action=false,direction=false;
 for(auto key:keys){action|=key==GB_KEY_A;direction|=key==GB_KEY_UP||key==GB_KEY_DOWN||key==GB_KEY_LEFT||key==GB_KEY_RIGHT;}
 if(action&&direction){
  GB_set_key_state(g,GB_KEY_A,true);run(g,200000);
  for(auto key:keys)if(key!=GB_KEY_A)GB_set_key_state(g,key,true);
  run(g,200000);
  for(auto key:keys)if(key!=GB_KEY_A)GB_set_key_state(g,key,false);
  run(g,200000);GB_set_key_state(g,GB_KEY_A,false);run(g,200000);return;
 }
 setKeys(g,keys,true);run(g,200000);releaseKeys(g,keys);
}
static void savePresetButton(GB_gameboy_t *g) {
 // Let Select settle through SameBoy's joypad bounce before pressing B.
 GB_set_key_state(g,GB_KEY_SELECT,true);run(g,200000);
 GB_set_key_state(g,GB_KEY_B,true);run(g,200000);
 GB_set_key_state(g,GB_KEY_B,false);run(g,200000);
 GB_set_key_state(g,GB_KEY_SELECT,false);run(g,200000);
}
static uint16_t tileMapBase(GB_gameboy_t *g) {
 return GB_safe_read_memory(g,0xFF40)&0x08?0x9C00:0x9800;
}
static uint8_t readDisplayHex(GB_gameboy_t *g,unsigned x,unsigned y) {
 size_t size=0;uint16_t bank=0;
 auto *vram=static_cast<uint8_t*>(GB_get_direct_access(g,GB_DIRECT_ACCESS_VRAM,&size,&bank));
 size_t addr=tileMapBase(g)-0x8000+y*32+x;
 unsigned hi=vram[addr],lo=vram[addr+1];
 if(hi<1||hi>16||lo<1||lo>16) throw std::runtime_error("LCD tile is not a hexadecimal digit at "+std::to_string(addr)+": "+std::to_string(hi)+","+std::to_string(lo)+" VRAM size="+std::to_string(size)+" bank="+std::to_string(bank));
 return uint8_t((hi-1)*16+(lo-1));
}
static uint8_t readDisplayDigit(GB_gameboy_t *g,unsigned x,unsigned y) {
 size_t size=0;uint16_t bank=0;auto *vram=static_cast<uint8_t*>(GB_get_direct_access(g,GB_DIRECT_ACCESS_VRAM,&size,&bank));
 auto tile=vram[tileMapBase(g)-0x8000+y*32+x];if(tile<1||tile>16) throw std::runtime_error("LCD tile is not a hex digit");return uint8_t(tile-1);
}
static uint8_t shapeDisplay(GB_gameboy_t *g){return readDisplayHex(g,11,6);}
static uint8_t offsetDisplay(GB_gameboy_t *g){return readDisplayHex(g,11,7);}
static uint8_t savedWaveShape(GB_gameboy_t *g,unsigned slot) {
 size_t size=0;uint16_t bank=0;auto *ram=static_cast<uint8_t*>(GB_get_direct_access(g,GB_DIRECT_ACCESS_CART_RAM,&size,&bank));
 if(size<264+slot*8) throw std::runtime_error("cart RAM too small for preset slot");
 return ram[256+slot*8+1];
}
static void checkShapeDisplay(GB_gameboy_t *g,unsigned expected) {
 run(g,100000);auto actual=shapeDisplay(g);
 if(actual!=expected) throw std::runtime_error("LCD shape display mismatch: expected "+std::to_string(expected)+", got "+std::to_string(actual));
}
static void enterShapeRow(GB_gameboy_t *g) {
 tapKey(g,GB_KEY_RIGHT);tapKey(g,GB_KEY_RIGHT);tapKey(g,GB_KEY_DOWN);
}
static void pressUiDelta(GB_gameboy_t *g,GB_key_t direction) {
 GB_set_key_state(g,GB_KEY_A,true);run(g,200000);
 GB_set_key_state(g,direction,true);run(g,200000);
}
static void finishUiDelta(GB_gameboy_t *g,GB_key_t direction) {
 releaseKeys(g,{direction});releaseKeys(g,{GB_KEY_A});
}
static void setShapePages(GB_gameboy_t *g,unsigned count,GB_key_t direction) {
 for(unsigned i=0;i<count;i++) tapChord(g,{GB_KEY_A,direction});
}
static void sendCC(GB_gameboy_t *g,uint8_t channel,uint8_t cc,uint8_t value) {
 midi(g,uint8_t(0xB0|channel),cc,value);run(g,100000);
}
static void expectWaveSlot(GB_gameboy_t *g,unsigned slot) {
 auto actual=waveRam(g),expected=activeWaveBank?(*activeWaveBank)[slot]:expectedDiagnosticSlot(slot);
 if(actual!=expected) throw std::runtime_error("expected Wave RAM slot "+std::to_string(slot));
}
static unsigned expectedMorphSlot(unsigned value) {
 return 32+std::min(31U,value*32U/128U);
}
static WaveBank readNibbleBank(const char *path) {
 std::ifstream input(path);if(!input)throw std::runtime_error(std::string("cannot open generated nibbles: ")+path);
 WaveBank bank{};
 for(unsigned slot=0;slot<64;slot++) for(unsigned sample=0;sample<32;sample++) {
  int nibble=-1;if(!(input>>nibble))throw std::runtime_error("nibbles.txt ended before 64 x 32 values");
  if(nibble<0||nibble>15)throw std::runtime_error("nibbles.txt value is outside 0..15");
  auto &byte=bank[slot][sample/2];if((sample&1)==0)byte=uint8_t(nibble<<4);else byte|=uint8_t(nibble);
 }
 std::string extra;if(input>>extra)throw std::runtime_error("nibbles.txt has extra values after slot 63");
 return bank;
}
static void checkActualWaveBank(GB_gameboy_t *g,const WaveBank &expected) {
 for(unsigned slot=0;slot<64;slot++) {
  const uint8_t value=uint8_t(slot==63?127:slot*2);
  sendCC(g,2,1,value);
  if(waveRam(g)!=expected[slot])throw std::runtime_error("CC1 Wave RAM mismatch at final-bank slot "+std::to_string(slot));
 }
 for(unsigned slot:{0U,16U,32U,63U,0U}) {
  sendCC(g,2,1,uint8_t(slot==63?127:slot*2));
  if(waveRam(g)!=expected[slot])throw std::runtime_error("repeated or boundary CC1 mismatch at slot "+std::to_string(slot));
 }
 for(unsigned value=0;value<128;value++) {
  sendCC(g,2,2,uint8_t(value));
  const unsigned slot=expectedMorphSlot(value);
  if(waveRam(g)!=expected[slot])throw std::runtime_error("CC2 Wave RAM mismatch at value "+std::to_string(value)+" expected slot "+std::to_string(slot));
 }

 auto verifyNote57=[&](const char *path){
  resetAudioMeasure();midi(g,0x92,57,110);run(g,1'000'000);
  double hz=channelFrequencyHz(g,2),rms=audioAcRms();
  std::cout<<"CC-path "+std::string(path)+" key57_hz="<<hz<<" ac_rms="<<rms<<"\n";
  if(std::abs(hz-220.0)>5.0||rms<1.0)throw std::runtime_error(std::string("CC sequence changed channel 3 note pitch or energy: ")+path);
  midi(g,0x82,57,0);run(g,500000);
 };
 sendCC(g,2,1,126);sendCC(g,2,2,0);verifyNote57("CC1 slot63 then CC2 slot32");
 sendCC(g,2,1,32);verifyNote57("CC1 slot16");
 sendCC(g,2,2,0);verifyNote57("CC2 slot32");

 // Keep one MIDI wave note held while the selected waveform is swept. Each
 // window must retain real output and the wave-channel status bit.
 sendCC(g,2,1,0);midi(g,0x92,57,110);run(g,100000);
 resetAudioMeasure();run(g,1'000'000);
 double rms=audioAcRms(),hz=channelFrequencyHz(g,2);
 std::cout<<"wave-note key=57 register_hz="<<hz<<" initial_ac_rms="<<rms<<"\n";
 if(rms<1.0||!(GB_safe_read_memory(g,0xFF26)&0x04))throw std::runtime_error("final wave bank note-on produced no continuing channel 3 energy");
 for(unsigned value=0;value<128;value++) {
  sendCC(g,2,2,uint8_t(value));resetAudioMeasure();run(g,250000);
  if(audioAcRms()<1.0||!(GB_safe_read_memory(g,0xFF26)&0x04))throw std::runtime_error("held channel 3 note lost audio after CC2 value "+std::to_string(value));
 }
 for(unsigned slot=1;slot<64;slot++) {
  sendCC(g,2,1,uint8_t(slot==63?127:slot*2));
  resetAudioMeasure();run(g,250000);
  if(audioAcRms()<1.0||!(GB_safe_read_memory(g,0xFF26)&0x04))throw std::runtime_error("held channel 3 note lost audio after CC1 slot "+std::to_string(slot));
 }
 midi(g,0x82,57,0);run(g,500000);
 std::cout<<"PASS: final-bank Wave RAM matches all 64 nibbles rows; all 128 CC2 values and held-note sweep pass\n";
}
static void expectMorphCC(GB_gameboy_t *g,unsigned value) {
 sendCC(g,2,2,uint8_t(value));expectWaveSlot(g,expectedMorphSlot(value));
}
static void checkPhase3(GB_gameboy_t *g,const WaveBank *expected=nullptr) {
 const WaveBank *oldBank=activeWaveBank;activeWaveBank=expected;
 sendCC(g,2,1,0);
 enterShapeRow(g);
 checkShapeDisplay(g,0);
 for(unsigned value:{16,32,48,63}) {tapChord(g,{GB_KEY_A,GB_KEY_UP});checkShapeDisplay(g,value);}
 tapChord(g,{GB_KEY_A,GB_KEY_UP});checkShapeDisplay(g,63); // saturates
 for(unsigned value:{47,31,15,0}) {tapChord(g,{GB_KEY_A,GB_KEY_DOWN});checkShapeDisplay(g,value);}
 tapChord(g,{GB_KEY_A,GB_KEY_DOWN});checkShapeDisplay(g,0); // saturates

 // CC2's complete 7-bit table: endpoints and every intermediate entry.
 for(unsigned value=0;value<128;value++) expectMorphCC(g,value);

 // Absolute controls are last-writer-wins, and local edits lock each lane.
 expectMorphCC(g,127);sendCC(g,2,1,0);expectWaveSlot(g,0);
 sendCC(g,2,1,126);expectWaveSlot(g,63);expectMorphCC(g,0);expectWaveSlot(g,32);
 // Real UI edit owns shape while held; CC1 is accepted once the button is released.
 pressUiDelta(g,GB_KEY_UP);unsigned uiShape=shapeDisplay(g);
 sendCC(g,2,1,126);expectWaveSlot(g,uiShape);finishUiDelta(g,GB_KEY_UP);
 sendCC(g,2,1,126);expectWaveSlot(g,63);

 // Move to morph row, set it through the UI, and prove CC2 respects then clears the lock.
 tapKey(g,GB_KEY_DOWN);tapChord(g,{GB_KEY_A,GB_KEY_UP});
 pressUiDelta(g,GB_KEY_UP);unsigned offset=offsetDisplay(g);
 sendCC(g,2,2,127); // locked CC2 must preserve UI offset
 expectWaveSlot(g,32+offset);finishUiDelta(g,GB_KEY_UP);
 expectMorphCC(g,127);

 // Poly mode's channel 5 CC1 aliases the wave selector.
 sendCC(g,4,1,0);expectWaveSlot(g,0);
 sendCC(g,4,1,64);expectWaveSlot(g,32);
 sendCC(g,4,1,127);expectWaveSlot(g,63);
 sample_energy=0;midi(g,0x90,57,110);run(g,500000);
 if(!(GB_safe_read_memory(g,0xFF26)&1)||sample_energy<=0) throw std::runtime_error("channel 5 CC1 corrupted subsequent MIDI processing");
 midi(g,0x80,57,0);run(g,100000);

 // Preset saves and recalls are performed through the GB buttons in one powered session.
 std::cout<<"phase3: checking preset recalls\n";
 tapKey(g,GB_KEY_UP); // return from morph row to shape row
 setShapePages(g,4,GB_KEY_UP);checkShapeDisplay(g,63);
 expectMorphCC(g,127);
 for(unsigned i=0;i<7;i++) tapKey(g,GB_KEY_DOWN); // WAV preset row (column 3, row 8)
 savePresetButton(g); // stable Select, then B: save preset 0
 std::cout<<"phase3: preset 0 stored shape byte="<<unsigned(savedWaveShape(g,0))<<"\n";

 for(unsigned i=0;i<7;i++) tapKey(g,GB_KEY_UP);
 setShapePages(g,4,GB_KEY_DOWN); // 63 -> 0
 for(unsigned i=0;i<5;i++) tapChord(g,{GB_KEY_A,GB_KEY_RIGHT});
 expectMorphCC(g,64); // CC2 morph is active at offset 16
 sendCC(g,2,1,10); // last writer selects low absolute slot 5 while retaining morph
 checkShapeDisplay(g,5);expectWaveSlot(g,5);
 for(unsigned i=0;i<7;i++) tapKey(g,GB_KEY_DOWN);
 tapChord(g,{GB_KEY_B}); // preset 0 recall
 std::cout<<"phase3: preset 0 recalled shape="<<unsigned(shapeDisplay(g))<<"\n";
 checkShapeDisplay(g,63);expectWaveSlot(g,63);

 // Save a low shape in preset 1 while morph is active, then recall over different live values.
 for(unsigned i=0;i<7;i++) tapKey(g,GB_KEY_UP);
 setShapePages(g,4,GB_KEY_DOWN);for(unsigned i=0;i<5;i++)tapChord(g,{GB_KEY_A,GB_KEY_RIGHT});
 expectMorphCC(g,64);sendCC(g,2,1,10);
 checkShapeDisplay(g,5);expectWaveSlot(g,5);
 for(unsigned i=0;i<7;i++)tapKey(g,GB_KEY_DOWN);
 std::cout<<"phase3: preset 1 selector="<<unsigned(readDisplayDigit(g,11,13))<<" pre-save shape="<<unsigned(shapeDisplay(g))<<"\n";
 tapChord(g,{GB_KEY_A,GB_KEY_RIGHT}); // select preset 1
 if(readDisplayDigit(g,11,13)!=1) throw std::runtime_error("preset 1 selector did not change to 1");
 savePresetButton(g); // stable Select, then B: save preset 1
 std::cout<<"phase3: preset 1 stored shape byte="<<unsigned(savedWaveShape(g,1))<<"\n";
 tapChord(g,{GB_KEY_B}); // immediate real-button recall confirms this slot was written
 std::cout<<"phase3: immediate preset 1 recall shape="<<unsigned(shapeDisplay(g))<<"\n";
 checkShapeDisplay(g,5);expectWaveSlot(g,5);
 for(unsigned i=0;i<7;i++)tapKey(g,GB_KEY_UP);
 setShapePages(g,4,GB_KEY_UP);expectMorphCC(g,0);sendCC(g,2,1,127);
 checkShapeDisplay(g,63);expectWaveSlot(g,63);
 for(unsigned i=0;i<7;i++)tapKey(g,GB_KEY_DOWN);
 if(readDisplayDigit(g,11,13)!=1) throw std::runtime_error("preset selector changed before recall");
 tapChord(g,{GB_KEY_B});
 std::cout<<"phase3: preset 1 recalled shape="<<unsigned(shapeDisplay(g))<<"\n";
 checkShapeDisplay(g,5);expectWaveSlot(g,5);
 std::cout<<"PASS: CC2 full map, last-writer and edit locks, ch5 CC1, LCD paging/saturation, and preset 0/1 save-recall\n";
 activeWaveBank=oldBank;
}
int main(int argc,char**argv) try {
 setbuf(stdout,nullptr);
 if(argc<2||argc>6)throw std::runtime_error("usage: SameBoyMgbVerify ROM.gb [channel-0-to-3] [stock|diagnostic|phase3|wave64] [cgb|dmg] [nibbles.txt]");
 unsigned only=argc>=3?unsigned(std::stoi(argv[2])):99; if(only>3&&only!=99)throw std::runtime_error("channel must be 0..3");
 std::string mode=argc>=4?argv[3]:"stock"; if(mode!="stock"&&mode!="diagnostic"&&mode!="phase3"&&mode!="wave64")throw std::runtime_error("mode must be stock, diagnostic, phase3, or wave64");
 std::string model=argc>=5?argv[4]:"cgb";if(model!="cgb"&&model!="dmg")throw std::runtime_error("model must be cgb or dmg");
 if(mode=="wave64"&&argc<6)throw std::runtime_error("wave64 mode requires nibbles.txt as argument 5");
 dmg_model=model=="dmg";
 auto g=GB_init(GB_alloc(),dmg_model?GB_MODEL_DMG_B:GB_MODEL_CGB_C);if(!g)throw std::runtime_error("GB_init failed");
 GB_set_async_input_callback(g,nullptr); // The offline harness never reads the interactive debugger.
 if(GB_load_rom(g,argv[1]))throw std::runtime_error("ROM load failed");
 GB_set_boot_rom_load_callback(g,bootload);GB_reset(g);static uint32_t pixels[160*144];GB_set_pixels_output(g,pixels);GB_apu_set_sample_callback(g,audio);GB_set_rgb_encode_callback(g,rgb);GB_set_vblank_callback(g,vblank);GB_set_sample_rate(g,44100);run(g,60'000'000);
 resetAudioMeasure();run(g,1'000'000);double quietEnergy=sample_energy,quietRms=audioAcRms();
 std::cout<<"quiet_energy="<<quietEnergy<<" quiet_ac_rms="<<quietRms<<" samples="<<samples
          <<" SC="<<std::hex<<int(GB_safe_read_memory(g,0xFF02))<<" SB="<<int(GB_safe_read_memory(g,0xFF01))<<std::dec<<"\n";
 auto p=GB_get_pixels_output(g);unsigned varied=0;for(size_t i=1;i<160*144;i++)varied+=p[i]!=p[0];
 std::cout<<"lcd_nonuniform_pixels="<<varied<<"\n";if(varied<10)throw std::runtime_error("LCD output stayed blank");
 for(unsigned c=0;c<4;c++){
  if(only!=99&&c!=only)continue;
  midi(g,0x90|c,57,110);resetAudioMeasure();run(g,1'000'000);uint16_t envRegs[]={0xFF12,0xFF17,0xFF1C,0xFF21};
  double noteRms=audioAcRms();
  std::cout<<"channel_"<<c+1<<"_sample_energy="<<sample_energy<<" ac_rms="<<noteRms<<" samples="<<samples
          <<" nr52="<<std::hex<<int(GB_safe_read_memory(g,0xFF26))<<" nr12="<<std::hex<<int(GB_safe_read_memory(g,envRegs[0]))
          <<" nr17="<<int(GB_safe_read_memory(g,envRegs[1]))<<" nr1c="<<int(GB_safe_read_memory(g,envRegs[2]))
          <<" nr21="<<int(GB_safe_read_memory(g,envRegs[3]))<<std::dec<<"\n";
  if(c<3){double hz=channelFrequencyHz(g,c);std::cout<<"channel_"<<c+1<<" MIDI57_register_hz="<<hz<<"\n";if(c==2&&std::abs(hz-220.0)>5.0)throw std::runtime_error("channel 3 MIDI 57 is outside 220 Hz tolerance");}
  if(samples==0||noteRms<=quietRms*1.05+1.0||!(GB_safe_read_memory(g,0xFF26)&(1<<c)))
   throw std::runtime_error("MIDI did not raise this channel's AC audio above the equal-duration quiet baseline");
  midi(g,0x80|c,57,0);resetAudioMeasure();run(g,1'000'000);double postRms=audioAcRms();
  std::cout<<"channel_"<<c+1<<"_post_noteoff_ac_rms="<<postRms<<"\n";
  double postLimit=std::max(quietRms*1.5,quietRms+noteRms*0.50+1.0);
  if(postRms>postLimit)throw std::runtime_error("channel "+std::to_string(c+1)+" did not fall substantially toward quiet after note-off");
 }
 if(mode=="diagnostic"||mode=="phase3") {
  if(only==99||only==2) checkDiagnosticBank(g);
 } else if(mode=="stock"&&(only==99||only==2)) {
  const uint8_t expected[3][16]={{0x01,0x23,0x45,0x67,0x89,0xAB,0xCD,0xEF,0xFE,0xDC,0xBA,0x98,0x76,0x54,0x32,0x10},
    {0x16,0x13,0xAA,0xB3,0x25,0x81,0xE8,0x2A,0x1B,0xEB,0xF8,0x85,0xE1,0x28,0xFF,0xA4},
    {0xFF,0x82,0xBB,0x85,0xEF,0xD4,0x7C,0xA1,0x05,0xB4,0xFF,0xC1,0x95,0x27,0x30,0x03}};
  const int values[]={0,64,127};
  for(int n=0;n<3;n++){int v=values[n];midi(g,0xB2,1,v);run(g,100000);GB_write_memory(g,0xFF1A,0);bool match=true;std::printf("cc1=%d wave_ram=",v);for(int i=0;i<16;i++){auto x=GB_safe_read_memory(g,0xFF30+i);std::printf("%02X",x);match &= x==expected[n][i];}std::puts("");if(!match)throw std::runtime_error("stock CC1 selection did not load expected Wave RAM slot");}
 }
 if(mode=="phase3"&&(only==99||only==2)) checkPhase3(g);
 if(mode=="wave64"&&(only==99||only==2)) {auto expected=readNibbleBank(argv[5]);checkActualWaveBank(g,expected);checkPhase3(g,&expected);}
 GB_free(g);GB_dealloc(g);return 0;
}catch(const std::exception&e){std::cerr<<"FAIL: "<<e.what()<<"\n";return 1;}
