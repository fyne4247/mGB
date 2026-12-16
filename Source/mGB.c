/* Modified by fyne4247 for mGB Wave64 on 2026-12-16 from trash80/mGB 1.3.3 (GPL v2). */
#include <gb/gb.h>
#include <mGB.h>
#include <gb/isr.h>

/* Serial MIDI input ring buffer state used by the assembly parser. */
UBYTE serialBuffer[256];
UBYTE serialBufferPosition;
UBYTE serialBufferReadPosition;

/* Receive each Game Boy link transfer into the MIDI parser ring buffer. */
void asmUpdateSerial(void) __critical __interrupt
{
    serialBuffer[++serialBufferPosition] = SB_REG;
    SC_REG = 0x80U;
}

ISR_VECTOR(VECTOR_SERIAL, asmUpdateSerial)

void printbyte(UBYTE v1, UBYTE v2, UBYTE v3)
{
	bkg[0] = (v1 >> 4)+1;
	bkg[1] = (0x0F & v1)+1;

	bkg[2] = 0;

	bkg[3] = (v2 >> 4)+1;
	bkg[4] = (0x0F & v2)+1;

	bkg[5] = 0;

	bkg[6] = (v3 >> 4)+1;
	bkg[7] = (0x0F & v3)+1;

	bkg[8] = 0;
	set_bkg_tiles(1,16,10,1,bkg);
}

#include <mGBSynthPitchFunctions.c>
#include <mGBSynthCommonFunctions.c>
#include <mGBDisplayFunctions.c>
#include <mGBMemoryFunctions.c>
#include <mGBUserFunctions.c>

void setSoundDefaults()
{
  NR52_REG = 0x8FU;  //Turn sound on
  NR50_REG = 0x77U;  //Turn on Pulses outs

  setOutputPan(0U, 64U);
  setOutputPan(1U, 64U);
  setOutputPan(2U, 64U);
  setOutputPan(3U, 64U);

  asmLoadWav(wavDataOffset); //tRIANGLE
  NR32_REG = 0x00U;

  NR44_REG = 0x80U;
  NR41_REG = 0x3FU; //sound length
}

void testSynths()
{
	addressByte = 0x40;
	valueByte = 0x7F;
	asmPlayNotePu1();
}


void main()
{
    disable_interrupts();
	  cpu_fast();
		checkMemory();
		displaySetup();
		setSoundDefaults();
  	add_TIM(updateSynths);

		loadDataSet(0x00U);
		loadDataSet(0x01U);
		loadDataSet(0x02U);
		loadDataSet(0x03U);
    SC_REG = 0x80U; /* Arm the external-clock link receive. */
    enable_interrupts();


  /* Set TMA to divide clock by 0x100 */
  		TMA_REG = 0x00U;
  /* Set clock to 262144 Hertz */
  		TAC_REG = 0x05U;
  /* Handle VBL and TIM interrupts */

  set_interrupts(VBL_IFLAG | TIM_IFLAG | SIO_IFLAG);

	SHOW_BKG;
	SHOW_SPRITES;

	showSplashScreen();
	delay(2000);

	showMainScreen();
    printversion();
    //testSynths();
	asmMain();
}
