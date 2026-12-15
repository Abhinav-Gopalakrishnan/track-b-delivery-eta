# What makes deliveries late: one page for the operations team

From the model trained on 400,000 orders, Jan-Oct 2025. "Minutes added" is the average
effect on the predicted delivery time compared with a typical order (41 minutes), holding
everything else fixed. Source: `reports/drivers.json`.

## The five biggest drivers

| Driver | What we see | Minutes added |
|---|---|---|
| **Distance** | under 2 km: −7; 4-7 km: +5; 7-10 km: +15; over 10 km: +32 | biggest single driver |
| **Restaurant prep time** | quoted under 10 min: −9; 20-30 min: +5; over 30 min: +13 | almost as big as distance |
| **Traffic** | low: −4; medium: −2; high: +1.5; **jam: +9** | jams are a step change |
| **Orders already on the bike** | none: −3; 1: +0.4; 2: +4; **3-4: +8.5** | each stacked order costs ~3-4 min |
| **Vehicle** | motorcycle: −2.3; scooter: 0; EV scooter: +1; **bicycle: +9** | |

Smaller effects: rain +3 minutes; old town and the industrial zone +1.5 minutes (hard-to-find
addresses); low-rated riders (3.8 and below) +1.3 minutes, top-rated (4.4+) −1.6 minutes.

## Recommendations

1. **Cap stacking at 2 orders during jams and dinner peaks.** The third and fourth orders
   add about 4-5 minutes each to every order on that bike, and this is the one driver
   dispatch fully controls.
2. **Keep bicycles on short trips.** Bicycles add about 9 minutes on average, more than
   any other vehicle choice; rain adds another 3 minutes for everyone. Give longer trips,
   especially in rain, to motorcycles first.
3. **Treat a quoted prep time above 20 minutes as a signal.** Send the rider later, so they
   don't wait at the restaurant while their other orders get cold, and show the customer a
   longer estimate up front instead of apologising later.
4. **Show a range, not a single number.** About 3% of orders run very late for reasons
   nothing can predict (wrong address, breakdown); they cause all of our biggest misses.
   Showing "35-45 min" protects trust better than "38 min" that is sometimes 90.
5. **Collect traffic for every order.** When traffic is missing, our error is 40% larger
   (5.6 vs 4.0 minutes). It is the cheapest accuracy gain available.
6. **Plan for festival season.** Our error is about 9% higher during the festival
   (4.2 vs 3.9 minutes) because jams are more common and kitchens are busier. For 1-2 weeks
   after the festival, our estimates run about 1 minute too long, because recent history
   still reflects festival delays. Expect it, or add a festival calendar to the model (on
   our list).

## How good is the estimate today

On Nov-Dec 2025 orders the model was never trained on: off by **4.0 minutes on average**
(a fixed "39 minutes" for everyone is off by 12.1); **72%** of orders arrive within
±5 minutes of the estimate; **2.9%** arrive 10+ minutes later than estimated.
