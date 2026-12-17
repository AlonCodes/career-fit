from . import alljobs, jobmaster, linkedin

# SecretTLV is not here: its job board blocks automated requests, and we don't work around blocks.
SOURCES = {
    "linkedin": linkedin,
    "alljobs": alljobs,
    "jobmaster": jobmaster,
}
