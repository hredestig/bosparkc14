# Automating sending and reacting to emails to facilitate renting out a vacation home

I have an airbnb rental home. When I get a booking request, i must
first send an email to the park owners at garderen@dewerelt.nl to ask
receptionist if the home is available in their calendar. I have to
wait for a reply and if positive I can confirm the booking. When
payment has been done I need to forward the booking confirmation email
to garderen@dewerelt.nl. I would like to automate this process.

1. When new booking request, send email to park owner to ask for availability
2. Confirm booking request if answer is positive
3. When payment donee email comes from airbnb, forward to park owner.

I have the same setup via a different agency called
https://natuurhuisje.nl/ and need to followa almost the same process there:

1. When new booking request, send email to park owner to ask for availability
2. Confirm booking request if answer is positive
3. When payment done email comes from natuurhuisje, download linked
   pdf from that email and send that pdf to park owner.


## Technology used

-  Prefect flows on prefect cloud to run jobs via webhook trigger
-  ProxiMail to trigger the webhook
-  Some testing functionality for airbnb - perhaps by mocking airbnb
   or some existing utility?


Help me elaborate the details of this plan.
