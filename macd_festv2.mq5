//+------------------------------------------------------------------+
//|                                                      ProjectName |
//|                                      Copyright 2020, CompanyName |
//|                                       http://www.companyname.net |
//+------------------------------------------------------------------+
#property strict
#include <Trade\Trade.mqh>

enum ENUM_RANGE_MODE
  {
   RANGE_HISTOGRAM,
   RANGE_MACD
  };

input group "Strategy Settings"
input string   TradeSymbols    = "AUDUSD-H1,AUDUSD-D1,GBPUSD-H1,USDJPY-H4";
input int      MACD_Fast       = 12;
input int      MACD_Slow       = 26;
input int      MACD_Signal     = 9;
input int      MaxOpenTrades   = 20;
input int      MagicNumber     = 123457;
input bool     StrictHistogram = false;

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
input group "Range Filter Settings (Points)"
input bool            UseRangeFilter  = false;
input ENUM_RANGE_MODE RangeMode       = RANGE_HISTOGRAM;
input int             RangeMinPoints  = 10;
input int             RangeMaxPoints  = 500;

input group "Risk Management"
input double   ManualLotSize     = 0.1;
input double   StopLossPct       = 2.0;
input double   TargetProfitPct   = 5.0;
input int      MinDistancePoints = 200;

input group "Exit Settings"
input bool     ExitOnReverse     = false;
input bool     UseTrailing       = true;
input int      TrailingStepPoints = 20;

input group "MACD Entry Conditions"
input double   MinHistogramValue = 0.0;

input group "=== SESSION FILTER ==="
input bool     UseSessionFilter = true;
input bool     UseHourFilter    = true;
input string   AvoidHours       = "3,7,23";

input group "=== SESSION TIME FILTER ==="
input bool     UseAsianSession  = true;
input int      AsianStart       = 1;
input int      AsianEnd         = 9;
input bool     UseEuropeanSession = false;
input int      EuropeanStart    = 8;
input int      EuropeanEnd      = 16;
input bool     UseUSSession     = false;
input int      USStart          = 13;
input int      USEnd            = 22;

input group "=== DAY FILTER ==="
input bool     UseDayFilter     = true;
input bool     TradeMonday      = true;
input bool     TradeTuesday     = true;
input bool     TradeWednesday   = true;
input bool     TradeThursday    = true;
input bool     TradeFriday      = false;
input bool     TradeSunday      = true;

input group "=== MARKET CHECK ==="
input int      MarketOpenDelayMinutes = 3;

input group "=== DASHBOARD ==="
input bool     ShowDashboard       = true;
input int      DashboardX          = 20;
input int      DashboardY          = 30;
input int      DashboardFontSize   = 9;
input color    DashHeaderBg        = C'30,30,30';
input color    DashRowBg           = C'20,20,20';
input color    DashHeaderText      = clrWhite;
input color    DashTextColor       = C'200,200,200';
input color    DashProfitColor     = C'0,200,100';
input color    DashLossColor       = C'220,60,60';
input color    DashBorderColor     = C'60,60,60';

#define DASH_PREFIX "MACD_DASH_"

struct TickerTracker
  {
   ulong             ticket;
   double            maxSeenProfit;
   double            maxSeenPrice;
   string            symbol;
   ENUM_TIMEFRAMES   timeframe;
  };
TickerTracker tradeList[];

struct SymbolData
  {
   string            symbol;
   ENUM_TIMEFRAMES   timeframe;
   int               handleMACD;
   double            bufferMACD[];
   double            bufferSignal[];
   double            bufferHistogram[];
   datetime          lastEntryTime;
   double            lastEntryPrice;
  };
SymbolData symbolList[];

int      avoidHoursArray[];
CTrade   trade;
int      totalPairs = 0;

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
int OnInit()
  {
   trade.SetExpertMagicNumber(MagicNumber);
   ParseAvoidHours();
   if(!InitializeSymbols())
     {
      return(INIT_FAILED);
     }
   RecoverExistingPositions();
   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
void RecoverExistingPositions()
  {
   int total = PositionsTotal();
   for(int i = 0; i < total; i++)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      if(PositionGetInteger(POSITION_MAGIC) != MagicNumber)
         continue;
      string posSymbol = PositionGetString(POSITION_SYMBOL);
      string posComment = PositionGetString(POSITION_COMMENT);
      bool alreadyTracked = false;
      for(int j = 0; j < ArraySize(tradeList); j++)
        {
         if(tradeList[j].ticket == ticket)
           {
            alreadyTracked = true;
            break;
           }
        }
      if(alreadyTracked)
         continue;
      ENUM_TIMEFRAMES matchedTF = PERIOD_H1;
      bool found = false;
      if(posComment != "")
        {
         string parts[];
         int partCount = StringSplit(posComment, '-', parts);
         if(partCount >= 2)
           {
            ENUM_TIMEFRAMES commentTF = StringToTimeframe(parts[partCount - 1]);
            for(int k = 0; k < totalPairs; k++)
              {
               if(symbolList[k].symbol == posSymbol && symbolList[k].timeframe == commentTF)
                 {
                  matchedTF = commentTF;
                  found = true;
                  break;
                 }
              }
           }
        }
      if(!found)
        {
         for(int k = 0; k < totalPairs; k++)
           {
            if(symbolList[k].symbol == posSymbol)
              {
               matchedTF = symbolList[k].timeframe;
               found = true;
               break;
              }
           }
        }
      int size = ArraySize(tradeList);
      ArrayResize(tradeList, size + 1);
      tradeList[size].ticket = ticket;
      tradeList[size].maxSeenProfit = PositionGetDouble(POSITION_PROFIT);
      tradeList[size].symbol = posSymbol;
      tradeList[size].timeframe = matchedTF;
     }
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
ENUM_TIMEFRAMES StringToTimeframe(string tf)
  {
   StringToUpper(tf);
   if(tf == "M1")
      return PERIOD_M1;
   if(tf == "M5")
      return PERIOD_M5;
   if(tf == "M15")
      return PERIOD_M15;
   if(tf == "M30")
      return PERIOD_M30;
   if(tf == "H1")
      return PERIOD_H1;
   if(tf == "H4")
      return PERIOD_H4;
   if(tf == "D1")
      return PERIOD_D1;
   if(tf == "W1")
      return PERIOD_W1;
   if(tf == "MN1")
      return PERIOD_MN1;
   return PERIOD_H1;
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
string TimeframeToString(ENUM_TIMEFRAMES tf)
  {
   switch(tf)
     {
      case PERIOD_M1:
         return "M1";
      case PERIOD_M5:
         return "M5";
      case PERIOD_M15:
         return "M15";
      case PERIOD_M30:
         return "M30";
      case PERIOD_H1:
         return "H1";
      case PERIOD_H4:
         return "H4";
      case PERIOD_D1:
         return "D1";
      case PERIOD_W1:
         return "W1";
      case PERIOD_MN1:
         return "MN1";
     }
   return "H1";
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
bool InitializeSymbols()
  {
   string pairs[];
   totalPairs = StringSplit(TradeSymbols, ',', pairs);
   if(totalPairs == 0)
      return false;
   ArrayResize(symbolList, totalPairs);
   for(int i = 0; i < totalPairs; i++)
     {
      StringTrimLeft(pairs[i]);
      StringTrimRight(pairs[i]);
      string parts[];
      int partCount = StringSplit(pairs[i], '-', parts);
      if(partCount >= 2)
        {
         symbolList[i].symbol = parts[0];
         symbolList[i].timeframe = StringToTimeframe(parts[1]);
        }
      else
        {
         symbolList[i].symbol = pairs[i];
         symbolList[i].timeframe = PERIOD_H1;
        }
      if(!SymbolSelect(symbolList[i].symbol, true))
         return false;
      symbolList[i].handleMACD = iMACD(symbolList[i].symbol, symbolList[i].timeframe, MACD_Fast, MACD_Slow, MACD_Signal, PRICE_CLOSE);
      if(symbolList[i].handleMACD == INVALID_HANDLE)
         return false;
      ArraySetAsSeries(symbolList[i].bufferMACD, true);
      ArraySetAsSeries(symbolList[i].bufferSignal, true);
      ArraySetAsSeries(symbolList[i].bufferHistogram, true);
      symbolList[i].lastEntryTime = 0;
      symbolList[i].lastEntryPrice = 0;
     }
   return true;
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   for(int i = 0; i < totalPairs; i++)
     {
      if(symbolList[i].handleMACD != INVALID_HANDLE)
         IndicatorRelease(symbolList[i].handleMACD);
     }
   DeleteDashboard();
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
bool IsMarketOpen(string symbol)
  {
   if(SymbolInfoInteger(symbol, SYMBOL_TRADE_MODE) != SYMBOL_TRADE_MODE_FULL)
      return false;
   double spread = (double)SymbolInfoInteger(symbol, SYMBOL_SPREAD);
   if(spread > 100)
      return false;
   MqlDateTime dt;
   TimeCurrent(dt);
   int currentMinute = dt.hour * 60 + dt.min;
   int sessionStartMinute = AsianStart * 60;
   if(currentMinute >= sessionStartMinute && currentMinute < sessionStartMinute + MarketOpenDelayMinutes)
      return false;
   return true;
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
void ParseAvoidHours()
  {
   if(!UseHourFilter || AvoidHours == "")
      return;
   string hours[];
   int count = StringSplit(AvoidHours, ',', hours);
   ArrayResize(avoidHoursArray, count);
   for(int i = 0; i < count; i++)
     {
      StringTrimLeft(hours[i]);
      StringTrimRight(hours[i]);
      avoidHoursArray[i] = (int)StringToInteger(hours[i]);
     }
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
bool IsHourAvoided(int currentHour)
  {
   if(!UseHourFilter)
      return false;
   for(int i = 0; i < ArraySize(avoidHoursArray); i++)
     {
      if(avoidHoursArray[i] == currentHour)
         return true;
     }
   return false;
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
bool IsInSession(int currentHour, int startHour, int endHour)
  {
   if(startHour <= endHour)
      return (currentHour >= startHour && currentHour < endHour);
   else
      return (currentHour >= startHour || currentHour < endHour);
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
bool IsTradingSessionAllowed()
  {
   if(!UseSessionFilter)
      return true;
   MqlDateTime dt;
   TimeCurrent(dt);
   int currentHour = dt.hour;
   int currentDay = dt.day_of_week;
   if(UseDayFilter)
     {
      switch(currentDay)
        {
         case 0:
            if(!TradeSunday)
               return false;
            break;
         case 1:
            if(!TradeMonday)
               return false;
            break;
         case 2:
            if(!TradeTuesday)
               return false;
            break;
         case 3:
            if(!TradeWednesday)
               return false;
            break;
         case 4:
            if(!TradeThursday)
               return false;
            break;
         case 5:
            if(!TradeFriday)
               return false;
            break;
         case 6:
            return false;
        }
     }
   if(IsHourAvoided(currentHour))
      return false;
   bool inAllowedSession = false;
   if(UseAsianSession && IsInSession(currentHour, AsianStart, AsianEnd))
      inAllowedSession = true;
   if(UseEuropeanSession && IsInSession(currentHour, EuropeanStart, EuropeanEnd))
      inAllowedSession = true;
   if(UseUSSession && IsInSession(currentHour, USStart, USEnd))
      inAllowedSession = true;
   if(!UseAsianSession && !UseEuropeanSession && !UseUSSession)
      inAllowedSession = true;
   return inAllowedSession;
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
int CountTradesForPair(string symbol, ENUM_TIMEFRAMES timeframe)
  {
   int count = 0;
   for(int i = 0; i < ArraySize(tradeList); i++)
     {
      if(tradeList[i].symbol == symbol && tradeList[i].timeframe == timeframe)
        {
         if(PositionSelectByTicket(tradeList[i].ticket))
            count++;
        }
     }
   return count;
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
void OnTick()
  {
   bool sessionAllowed = IsTradingSessionAllowed();
   for(int s = 0; s < totalPairs; s++)
     {
      ProcessSymbol(s, sessionAllowed);
     }
   ManageExits();
   if(ShowDashboard)
      DrawDashboard();
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
void ProcessSymbol(int idx, bool sessionAllowed)
  {
   string symbol = symbolList[idx].symbol;
   ENUM_TIMEFRAMES timeframe = symbolList[idx].timeframe;
   if(!IsMarketOpen(symbol))
      return;

   if(CopyBuffer(symbolList[idx].handleMACD, 0, 0, 3, symbolList[idx].bufferMACD) < 3)
      return;
   if(CopyBuffer(symbolList[idx].handleMACD, 1, 0, 3, symbolList[idx].bufferSignal) < 3)
      return;

   ArrayResize(symbolList[idx].bufferHistogram, 3);
   for(int i = 0; i < 3; i++)
      symbolList[idx].bufferHistogram[i] = symbolList[idx].bufferMACD[i] - symbolList[idx].bufferSignal[i];




   double hist0 = symbolList[idx].bufferHistogram[0];
   double hist1 = symbolList[idx].bufferHistogram[1];
   double hist2 = symbolList[idx].bufferHistogram[2];

   bool isBuy  = (hist0 < 0 && hist0 > hist1);
   bool isSell = (hist0 > 0 && hist0 < hist1);

   bool strictOK = true;
   if(StrictHistogram)
     {
      if(isBuy)
         strictOK = (hist0 > hist1 && hist1 > hist2);
      else
         if(isSell)
            strictOK = (hist0 < hist1 && hist1 < hist2);
         else
            strictOK = false;
     }

   bool rangeOK = true;
   if(UseRangeFilter)
     {
      double point = SymbolInfoDouble(symbol, SYMBOL_POINT);
      double rawVal = (RangeMode == RANGE_HISTOGRAM) ? MathAbs(symbolList[idx].bufferHistogram[0]) : MathAbs(symbolList[idx].bufferMACD[0]);
      double valInPoints = (point > 0) ? (rawVal / point) : 0;
      if(valInPoints < RangeMinPoints || valInPoints > RangeMaxPoints)
         rangeOK = false;
     }

   int currentTrades = CountTradesForPair(symbol, timeframe);
   int limit = (MaxOpenTrades == 0) ? 1000 : MaxOpenTrades;
   datetime currentBarTime = iTime(symbol, timeframe, 0);

   if(currentTrades < limit && symbolList[idx].lastEntryTime != currentBarTime && sessionAllowed)
     {
      double ask = SymbolInfoDouble(symbol, SYMBOL_ASK);
      double bid = SymbolInfoDouble(symbol, SYMBOL_BID);
      double point = SymbolInfoDouble(symbol, SYMBOL_POINT);

      bool distanceOK = (symbolList[idx].lastEntryPrice == 0 || MathAbs(ask - symbolList[idx].lastEntryPrice) > MinDistancePoints * point);
      bool histogramOK = (MinHistogramValue == 0.0 || MathAbs(symbolList[idx].bufferHistogram[0]) >= MinHistogramValue);
      string tradeComment = symbol + "-" + TimeframeToString(timeframe);

      if(isBuy && distanceOK && histogramOK && strictOK && rangeOK)
        {
         if(trade.Buy(ManualLotSize, symbol, 0, 0, 0, tradeComment))
           {
            symbolList[idx].lastEntryTime = currentBarTime;
            symbolList[idx].lastEntryPrice = ask;
            RegisterTrade(trade.ResultOrder(), symbol, timeframe);
           }
        }
      else
         if(isSell && distanceOK && histogramOK && strictOK && rangeOK)
           {
            if(trade.Sell(ManualLotSize, symbol, 0, 0, 0, tradeComment))
              {
               symbolList[idx].lastEntryTime = currentBarTime;
               symbolList[idx].lastEntryPrice = bid;
               RegisterTrade(trade.ResultOrder(), symbol, timeframe);
              }
           }
     }
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
void RegisterTrade(ulong ticket, string symbol, ENUM_TIMEFRAMES timeframe)
  {
   int size = ArraySize(tradeList);
   ArrayResize(tradeList, size + 1);
   tradeList[size].ticket = ticket;
   tradeList[size].maxSeenProfit = 0;
   tradeList[size].maxSeenPrice = 0;
   tradeList[size].symbol = symbol;
   tradeList[size].timeframe = timeframe;
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
int GetPairIndex(string symbol, ENUM_TIMEFRAMES timeframe)
  {
   for(int i = 0; i < totalPairs; i++)
     {
      if(symbolList[i].symbol == symbol && symbolList[i].timeframe == timeframe)
         return i;
     }
   return -1;
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
void ManageExits()
  {
   double balance = AccountInfoDouble(ACCOUNT_BALANCE);

   for(int i = ArraySize(tradeList) - 1; i >= 0; i--)
     {
      if(!PositionSelectByTicket(tradeList[i].ticket))
        {
         ArrayRemove(tradeList, i, 1);
         continue;
        }
      string symbol = PositionGetString(POSITION_SYMBOL);
      if(!IsMarketOpen(symbol))
         continue;

      double profit = PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP);
      long posType = PositionGetInteger(POSITION_TYPE);
      double point = SymbolInfoDouble(symbol, SYMBOL_POINT);
      double currentPrice = (posType == POSITION_TYPE_BUY)
                            ? SymbolInfoDouble(symbol, SYMBOL_BID)
                            : SymbolInfoDouble(symbol, SYMBOL_ASK);


      if(profit > tradeList[i].maxSeenProfit)
         tradeList[i].maxSeenProfit = profit;
      if(posType == POSITION_TYPE_BUY)
        {
         if(currentPrice > tradeList[i].maxSeenPrice || tradeList[i].maxSeenPrice == 0)
            tradeList[i].maxSeenPrice = currentPrice;
        }
      else
        {
         if(currentPrice < tradeList[i].maxSeenPrice || tradeList[i].maxSeenPrice == 0)
            tradeList[i].maxSeenPrice = currentPrice;
        }


      double slUsd = (StopLossPct > 0) ? (StopLossPct / 100.0) * balance : 0;
      if(slUsd > 0 && profit <= -slUsd)
        {
         trade.PositionClose(tradeList[i].ticket);
         continue;
        }


      double tpUsd = (TargetProfitPct > 0) ? (TargetProfitPct / 100.0) * balance : 0;
      if(tpUsd > 0 && profit >= tpUsd)
        {
         if(!UseTrailing)
           {

            trade.PositionClose(tradeList[i].ticket);
            continue;
           }

        }


      if(UseTrailing && tpUsd > 0 && tradeList[i].maxSeenProfit >= tpUsd)
        {
         double trailStepPrice = TrailingStepPoints * point;
         if(posType == POSITION_TYPE_BUY)
           {
            double trailPrice = tradeList[i].maxSeenPrice - trailStepPrice;
            if(currentPrice <= trailPrice)
              {
               trade.PositionClose(tradeList[i].ticket);
               continue;
              }
           }
         else
           {
            double trailPrice = tradeList[i].maxSeenPrice + trailStepPrice;
            if(currentPrice >= trailPrice)
              {
               trade.PositionClose(tradeList[i].ticket);
               continue;
              }
           }
        }


      if(ExitOnReverse)
        {
         int idx = GetPairIndex(tradeList[i].symbol, tradeList[i].timeframe);
         if(idx >= 0)
           {
            double hist0 = symbolList[idx].bufferHistogram[0];
            double hist1 = symbolList[idx].bufferHistogram[1];
            if(posType == POSITION_TYPE_BUY && hist0 > 0 && hist0 < hist1)
              {
               trade.PositionClose(tradeList[i].ticket);
              }
            else
               if(posType == POSITION_TYPE_SELL && hist0 < 0 && hist0 > hist1)
                 {
                  trade.PositionClose(tradeList[i].ticket);
                 }
           }
        }
     }
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
void DeleteDashboard()
  {
   ObjectsDeleteAll(0, DASH_PREFIX);
   ChartRedraw();
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
void CreateRect(string name, int x, int y, int w, int h, color bgColor, color borderColor)
  {
   if(ObjectFind(0, name) < 0)
      ObjectCreate(0, name, OBJ_RECTANGLE_LABEL, 0, 0, 0);
   ObjectSetInteger(0, name, OBJPROP_XDISTANCE, x);
   ObjectSetInteger(0, name, OBJPROP_YDISTANCE, y);
   ObjectSetInteger(0, name, OBJPROP_XSIZE, w);
   ObjectSetInteger(0, name, OBJPROP_YSIZE, h);
   ObjectSetInteger(0, name, OBJPROP_BGCOLOR, bgColor);
   ObjectSetInteger(0, name, OBJPROP_BORDER_COLOR, borderColor);
   ObjectSetInteger(0, name, OBJPROP_BORDER_TYPE, BORDER_FLAT);
   ObjectSetInteger(0, name, OBJPROP_CORNER, CORNER_LEFT_UPPER);
   ObjectSetInteger(0, name, OBJPROP_BACK, false);
   ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
void CreateText(string name, int x, int y, string text, color clr, int fontSize, string font = "Consolas")
  {
   if(ObjectFind(0, name) < 0)
      ObjectCreate(0, name, OBJ_LABEL, 0, 0, 0);
   ObjectSetInteger(0, name, OBJPROP_XDISTANCE, x);
   ObjectSetInteger(0, name, OBJPROP_YDISTANCE, y);
   ObjectSetString(0, name, OBJPROP_TEXT, text);
   ObjectSetString(0, name, OBJPROP_FONT, font);
   ObjectSetInteger(0, name, OBJPROP_FONTSIZE, fontSize);
   ObjectSetInteger(0, name, OBJPROP_COLOR, clr);
   ObjectSetInteger(0, name, OBJPROP_CORNER, CORNER_LEFT_UPPER);
   ObjectSetInteger(0, name, OBJPROP_ANCHOR, ANCHOR_LEFT_UPPER);
   ObjectSetInteger(0, name, OBJPROP_BACK, false);
   ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);
  }

//+------------------------------------------------------------------+
//|                                                                  |
//+------------------------------------------------------------------+
void DrawDashboard()
  {
   int colWidths[] = {120, 60, 90, 100};
   int colGap = 12;
   int rowHeight = (int)(DashboardFontSize * 3.0);
   int headerHeight = (int)(DashboardFontSize * 3.4);
   int padX = 18;
   int padY = 8;
   int totalWidth = padX * 2;
   for(int c = 0; c < ArraySize(colWidths); c++)
      totalWidth += colWidths[c] + colGap;
   totalWidth -= colGap;
   int totalRows = totalPairs;
   int titleHeight = (int)(DashboardFontSize * 3.8);
   int sessionBarH = (int)(DashboardFontSize * 3.0);
   int totalHeight = titleHeight + sessionBarH + headerHeight + rowHeight * totalRows + padY * 2;
   int x = DashboardX;
   int y = DashboardY;
   CreateRect(DASH_PREFIX + "BG", x, y, totalWidth, totalHeight, DashRowBg, DashBorderColor);
   CreateRect(DASH_PREFIX + "TITLE_BG", x, y, totalWidth, titleHeight, DashHeaderBg, DashBorderColor);
   int titleTextY = y + (int)((titleHeight - DashboardFontSize - 2) / 2.0);
   CreateText(DASH_PREFIX + "TITLE", x + padX, titleTextY, "MACD FEST", DashHeaderText, DashboardFontSize + 1, "Consolas Bold");
   double totalPnL = 0;
   for(int i = 0; i < ArraySize(tradeList); i++)
     {
      if(PositionSelectByTicket(tradeList[i].ticket))
        {
         totalPnL += PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP);
        }
     }
   string pnlStr = (totalPnL >= 0 ? "+" : "") + DoubleToString(totalPnL, 2) + "$";
   color pnlClr = (totalPnL >= 0) ? DashProfitColor : DashLossColor;
   CreateText(DASH_PREFIX + "TOTAL_PNL", x + totalWidth - 115, titleTextY, pnlStr, pnlClr, DashboardFontSize + 1, "Consolas Bold");
   int yRow = y + titleHeight;
   CreateRect(DASH_PREFIX + "SESS_BG", x, yRow, totalWidth, sessionBarH, C'25,25,25', DashBorderColor);
   MqlDateTime dtNow;
   TimeCurrent(dtNow);
   int curHour = dtNow.hour;
   int curDay = dtNow.day_of_week;
   string activeSession = "";
   if(UseAsianSession && IsInSession(curHour, AsianStart, AsianEnd))
      activeSession += "Asian ";
   if(UseEuropeanSession && IsInSession(curHour, EuropeanStart, EuropeanEnd))
      activeSession += "London ";
   if(UseUSSession && IsInSession(curHour, USStart, USEnd))
      activeSession += "US ";
   if(activeSession == "")
      activeSession = "No Session";
   StringTrimRight(activeSession);
   bool tradingNow = IsTradingSessionAllowed();
   string pauseReason = "";
   if(!tradingNow && UseSessionFilter)
     {
      string dayNames[] = {"Sun","Mon","Tue","Wed","Thu","Fri","Sat"};
      bool dayAllowed = true;
      if(UseDayFilter)
        {
         switch(curDay)
           {
            case 0:
               dayAllowed = TradeSunday;
               break;
            case 1:
               dayAllowed = TradeMonday;
               break;
            case 2:
               dayAllowed = TradeTuesday;
               break;
            case 3:
               dayAllowed = TradeWednesday;
               break;
            case 4:
               dayAllowed = TradeThursday;
               break;
            case 5:
               dayAllowed = TradeFriday;
               break;
            case 6:
               dayAllowed = false;
               break;
           }
         if(!dayAllowed)
            pauseReason = dayNames[curDay];
        }
      if(pauseReason == "" && IsHourAvoided(curHour))
         pauseReason = "Hour " + IntegerToString(curHour);
      if(pauseReason == "")
         pauseReason = "Off-Session";
     }
   color statusColor = tradingNow ? DashProfitColor : DashLossColor;
   string statusLabel = tradingNow ? "ACTIVE" : "PAUSED";
   if(pauseReason != "")
      statusLabel = statusLabel + "(" + pauseReason + ")";
   int sessTextY = yRow + (int)((sessionBarH - DashboardFontSize) / 2.0);
   string timeStr = StringFormat("%02d:%02d", dtNow.hour, dtNow.min);
   CreateText(DASH_PREFIX + "SESS_LBL", x + padX, sessTextY, timeStr + "  " + activeSession, C'160,160,160', DashboardFontSize - 1);
   CreateText(DASH_PREFIX + "SESS_STS", x + totalWidth - 130, sessTextY, statusLabel, statusColor, DashboardFontSize - 1, "Consolas Bold");
   yRow += sessionBarH;
   CreateRect(DASH_PREFIX + "HDR_BG", x, yRow, totalWidth, headerHeight, DashHeaderBg, DashBorderColor);
   string headers[] = {"SYMBOL", "TF", "TRADES", "PNL"};
   int cx = x + padX;
   int hdrTextY = yRow + (int)((headerHeight - DashboardFontSize) / 2.0);
   for(int c = 0; c < 4; c++)
     {
      CreateText(DASH_PREFIX + "H" + IntegerToString(c), cx, hdrTextY, headers[c], DashHeaderText, DashboardFontSize, "Consolas Bold");
      cx += colWidths[c] + colGap;
     }
   yRow += headerHeight;
   for(int i = 0; i < totalPairs; i++)
     {
      string sym = symbolList[i].symbol;
      ENUM_TIMEFRAMES tf = symbolList[i].timeframe;
      int trades = 0;
      double pairPnL = 0;
      for(int j = 0; j < ArraySize(tradeList); j++)
        {
         if(tradeList[j].symbol == sym && tradeList[j].timeframe == tf)
           {
            if(PositionSelectByTicket(tradeList[j].ticket))
              {
               trades++;
               pairPnL += PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP);
              }
           }
        }
      color rowBg = (i % 2 == 0) ? DashRowBg : C'26,26,26';
      CreateRect(DASH_PREFIX + "ROW" + IntegerToString(i), x, yRow, totalWidth, rowHeight, rowBg, rowBg);
      cx = x + padX;
      int ty = yRow + (int)((rowHeight - DashboardFontSize) / 2.0);
      CreateText(DASH_PREFIX + "S" + IntegerToString(i), cx, ty, sym, DashTextColor, DashboardFontSize);
      cx += colWidths[0] + colGap;
      CreateText(DASH_PREFIX + "T" + IntegerToString(i), cx, ty, TimeframeToString(tf), DashTextColor, DashboardFontSize);
      cx += colWidths[1] + colGap;
      color tradeClr = (trades > 0) ? DashProfitColor : DashTextColor;
      CreateText(DASH_PREFIX + "N" + IntegerToString(i), cx, ty, IntegerToString(trades), tradeClr, DashboardFontSize);
      cx += colWidths[2] + colGap;
      string rowPnlStr = (pairPnL >= 0 ? "+" : "") + DoubleToString(pairPnL, 2);
      color rowPnlClr = DashTextColor;
      if(pairPnL > 0.01)
         rowPnlClr = DashProfitColor;
      if(pairPnL < -0.01)
         rowPnlClr = DashLossColor;
      CreateText(DASH_PREFIX + "P" + IntegerToString(i), cx, ty, rowPnlStr, rowPnlClr, DashboardFontSize);
      yRow += rowHeight;
     }
   ChartRedraw();
  }
//+------------------------------------------------------------------+
