API reference
=============

Client
------

.. autoclass:: bde.BdEClient
   :members:
   :undoc-members:
   :show-inheritance:
   :exclude-members: distribution, project_url, default_base_url,
      default_timeout, rate_limit, retry_policy, logger, error_class,
      default_cache_ttl, force_user_agent

Data objects
------------

.. autoclass:: bde.LatestValue
   :members:

.. autoclass:: bde.SeriesInfo
   :members:

Exceptions
----------

.. autoexception:: bde.BdEError
   :show-inheritance:

.. autoexception:: bde.BdEHTTPError
   :show-inheritance:

.. autoexception:: bde.SeriesNotFoundError
   :show-inheritance:

Command line
------------

.. autofunction:: bde.cli.main

.. autofunction:: bde.cli.cli
